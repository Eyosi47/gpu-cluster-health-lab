from datetime import timedelta
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "check.py"
sys.path.insert(0, str(SCRIPT.parent))
from check import evaluate, parse, timestamp

NOW = "2026-12-21T14:00:00Z"


def evidence():
    return [
        {"step": step, "result": "pass", "reference": f"demo-{step}", "at": f"2026-12-21T{hour}:00:00Z"}
        for step, hour in zip(("backup", "restore", "smoke"), ("11", "12", "13"))
    ]


class HandoffTests(unittest.TestCase):
    def report(self, rows):
        return evaluate(parse(rows), timestamp(NOW), timedelta(hours=24))

    def test_ready_independent_of_input_row_order(self):
        self.assertEqual(self.report(evidence()[::-1])["status"], "ready")

    def test_smoke_pass_cannot_override_missing_backup(self):
        report = self.report(evidence()[1:])
        self.assertEqual(report["handoff"]["reason"], "missing_evidence")
        self.assertEqual(report["handoff"]["owner"], "Backup operator")
        self.assertEqual(report["checks"][2]["status"], "skipped")

    def test_backup_age_boundary_and_stale(self):
        rows = evidence()
        rows[0]["at"] = "2026-12-20T09:00:00-05:00"
        self.assertEqual(self.report(rows)["status"], "ready")
        rows[0]["at"] = "2026-12-20T13:59:59Z"
        self.assertEqual(self.report(rows)["handoff"]["reason"], "stale_backup_verification")

    def test_out_of_order(self):
        rows = evidence()
        rows[1]["at"] = "2026-12-21T10:00:00Z"
        result = self.report(rows)
        self.assertEqual(result["handoff"]["reason"], "out_of_order")
        self.assertEqual(result["checks"][2]["status"], "skipped")

    def test_future_evidence(self):
        rows = evidence()
        rows[2]["at"] = "2026-12-21T15:00:00Z"
        self.assertEqual(self.report(rows)["handoff"]["reason"], "future_evidence")

    def test_reported_failure(self):
        rows = evidence()
        rows[1]["result"] = "fail"
        report = self.report(rows)
        self.assertEqual(report["handoff"]["reason"], "reported_failure")
        self.assertEqual(report["handoff"]["owner"], "Data operator")

    def test_duplicate_and_missing_offset_are_invalid(self):
        rows = evidence()
        with self.assertRaises(ValueError):
            parse(rows + rows[:1])
        rows[0]["at"] = "2026-12-21T11:00:00"
        with self.assertRaises(ValueError):
            parse(rows)

    def test_cli_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "evidence.json"
            for contents, exit_code in [(json.dumps(evidence()), 0), ("[]", 1), ("{", 2)]:
                file.write_text(contents, encoding="utf-8")
                with self.subTest(exit_code=exit_code):
                    result = subprocess.run([sys.executable, str(SCRIPT), str(file), "--as-of", NOW],
                                            capture_output=True, text=True)
                    self.assertEqual(result.returncode, exit_code)
                    if exit_code == 2:
                        self.assertEqual(result.stdout, "")
                        self.assertIn("Invalid evidence", result.stderr)
                    else:
                        self.assertIn("status", json.loads(result.stdout))
