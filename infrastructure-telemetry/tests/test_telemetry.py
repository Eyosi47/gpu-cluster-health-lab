import base64
import copy
import gzip
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aws_adapter import bedrock_rank, handle
from telemetry import add_model_ranking, analyze


def sample(**updates):
    return {"id": "one", "service": "api", "timestamp": "2026-01-01T00:00:00Z",
            "level": "ERROR", "code": "DB_TIMEOUT", **updates}


def envelope(message_type="DATA_MESSAGE"):
    logs = [{"id": "one", "timestamp": 1767225600000, "message": json.dumps(sample())}]
    data = gzip.compress(json.dumps({"messageType": message_type, "logEvents": logs}).encode())
    return {"awslogs": {"data": base64.b64encode(data).decode()}}


class Tests(unittest.TestCase):
    def test_cli_fixture(self):
        root = Path(__file__).resolve().parents[1]
        run = subprocess.run([sys.executable, str(root / "telemetry.py"),
                              str(root / "examples/demo.jsonl")], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual((report["accepted"], report["rejected"], report["duplicates"]), (5, 1, 1))
        self.assertEqual(report["unclassified_errors"], 1)
        self.assertEqual([f["event_count"] for f in report["findings"]], [2, 1])

    def test_windows_and_timezones(self):
        report = analyze([sample(id="three", timestamp="2026-01-01T00:06:00Z"),
                          sample(id="two", timestamp="2025-12-31T19:04:00-05:00"),
                          sample()])
        self.assertEqual([f["event_count"] for f in report["findings"]], [2, 1])

    def test_invalid_records(self):
        report = analyze([None, [], sample(level=[]), sample(timestamp="2026-01-01"),
                          sample(service="../x"), sample(code=[]), sample(id="%")])
        self.assertEqual(report["rejected"], 7)

    def test_limits(self):
        with self.assertRaises(ValueError):
            analyze([None] * 1001)

    def test_model_sees_only_bounded_facts(self):
        report = analyze([sample(message="password=secret")])
        original = copy.deepcopy(report)
        model = Mock(return_value='{"priority":["F0001"]}')
        ranked = add_model_ranking(report, model)
        model.assert_called_once_with([{"finding_id": "F0001", "code": "DB_TIMEOUT",
                                        "event_count": 1}])
        self.assertEqual(ranked["model_priority"], ["F0001"])
        self.assertEqual(report, original)

    def test_rejects_unsupported_model_output(self):
        report = analyze([sample()])
        for invalid in ('oops', '{"priority":["F9999"]}', '{"priority":["F0001","F0001"]}',
                        '{"priority":[{}]}', '{"priority":["F0001"],"root_cause":"unknown"}'):
            with self.subTest(response=invalid):
                self.assertEqual(add_model_ranking(report, lambda _: invalid)["model_status"], "fallback")
        self.assertEqual(add_model_ranking(report, Mock(side_effect=RuntimeError))["model_status"],
                         "fallback")

    def test_cloudwatch_to_s3(self):
        s3 = Mock()
        event = envelope()
        first = handle(event, s3, "demo-bucket")
        second = handle(event, s3, "demo-bucket")
        self.assertEqual(first, second)
        kwargs = s3.put_object.call_args.kwargs
        self.assertEqual(kwargs["Bucket"], "demo-bucket")
        self.assertEqual(kwargs["ServerSideEncryption"], "AES256")
        self.assertEqual(json.loads(kwargs["Body"])["findings"][0]["code"], "DB_TIMEOUT")

    def test_control_message(self):
        s3 = Mock()
        self.assertEqual(handle(envelope("CONTROL_MESSAGE"), s3, "demo-bucket"),
                         {"status": "ignored_control"})
        s3.put_object.assert_not_called()

    def test_invalid_envelope(self):
        s3 = Mock()
        with self.assertRaises(ValueError):
            handle({"awslogs": {"data": "!"}}, s3, "demo-bucket")
        s3.put_object.assert_not_called()

    def test_bedrock_converse_contract(self):
        client = Mock()
        client.converse.return_value = {
            "stopReason": "end_turn",
            "output": {"message": {"content": [{"text": '{"priority":["F0001"]}'}]}},
        }
        self.assertEqual(json.loads(bedrock_rank(client, "model", [])), {"priority": ["F0001"]})
        self.assertEqual(client.converse.call_args.kwargs["modelId"], "model")
