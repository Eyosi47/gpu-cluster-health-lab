from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "route_intent.py"
sys.path.insert(0, str(SCRIPT.parent))
from route_intent import evaluate


def snapshot():
    return {
        "attachments": [
            {"id": "app", "route_table": "app-table", "cidrs": ["10.10.0.0/16", "2001:db8:1::/48"]},
            {"id": "shared", "route_table": "shared-table", "cidrs": ["10.20.0.0/16", "2001:db8:2::/48"]},
            {"id": "sandbox", "route_table": "isolated-table", "cidrs": ["10.30.0.0/16"]},
        ],
        "route_tables": [
            {"id": "app-table", "routes": [{"cidr": "10.20.0.0/16", "target": "shared"},
                                           {"cidr": "2001:db8:2::/48", "target": "shared"}]},
            {"id": "shared-table", "routes": [{"cidr": "10.10.0.0/16", "target": "app"},
                                              {"cidr": "2001:db8:1::/48", "target": "app"}]},
            {"id": "isolated-table", "routes": []},
        ],
        "checks": [
            {"name": "app-shared", "source": "app", "source_ip": "10.10.1.10",
             "destination": "shared", "destination_ip": "10.20.1.10", "expected": "allow"},
            {"name": "app-sandbox", "source": "app", "source_ip": "10.10.1.10",
             "destination": "sandbox", "destination_ip": "10.30.1.10", "expected": "deny"},
        ],
    }


class RouteIntentTests(unittest.TestCase):
    def test_associated_tables_and_both_directions(self):
        result = evaluate(snapshot())
        self.assertEqual((result["status"], result["passed"], result["failed"]), ("pass", 2, 0))
        flow = result["checks"][0]
        self.assertEqual(flow["forward"]["route_table"], "app-table")
        self.assertEqual(flow["reverse"]["route_table"], "shared-table")
        self.assertEqual(flow["forward"]["target"], "shared")
        self.assertEqual(flow["reverse"]["target"], "app")
        self.assertEqual(result["checks"][1]["observed"], "deny")

    def test_missing_return_route_is_asymmetric(self):
        data = snapshot()
        data["route_tables"][1]["routes"] = []
        flow = evaluate(data)["checks"][0]
        self.assertEqual(flow["observed"], "asymmetric")
        self.assertFalse(flow["passed"])
        self.assertEqual(flow["reverse"]["outcome"], "no_route")

    def test_most_specific_blackhole_overrides_broader_route(self):
        data = snapshot()
        data["route_tables"][0]["routes"].insert(0, {"cidr": "10.20.1.0/24", "target": "blackhole"})
        flow = evaluate(data)["checks"][0]
        self.assertEqual(flow["forward"]["matched_prefix"], "10.20.1.0/24")
        self.assertEqual(flow["forward"]["outcome"], "blackhole")
        self.assertEqual(flow["observed"], "asymmetric")

    def test_bidirectional_unintended_route_fails_isolation(self):
        data = snapshot()
        data["route_tables"][0]["routes"].append({"cidr": "10.30.0.0/16", "target": "sandbox"})
        data["route_tables"][2]["routes"].append({"cidr": "10.10.0.0/16", "target": "app"})
        flow = evaluate(data)["checks"][1]
        self.assertEqual(flow["observed"], "allow")
        self.assertFalse(flow["passed"])

    def test_misdirection_to_other_attachment_never_passes_as_deny(self):
        data = snapshot()
        data["route_tables"][0]["routes"].append({"cidr": "0.0.0.0/0", "target": "shared"})
        flow = evaluate(data)["checks"][1]
        self.assertEqual(flow["observed"], "misdirected")
        self.assertEqual(flow["forward"]["matched_prefix"], "0.0.0.0/0")
        self.assertFalse(flow["passed"])

    def test_both_blackholed_or_missing_is_denied(self):
        data = snapshot()
        data["route_tables"][0]["routes"].append({"cidr": "10.30.0.0/16", "target": "blackhole"})
        flow = evaluate(data)["checks"][1]
        self.assertEqual(flow["observed"], "deny")
        self.assertEqual(flow["forward"]["outcome"], "blackhole")
        self.assertTrue(flow["passed"])

    def test_ipv6_uses_only_ipv6_prefixes(self):
        data = snapshot()
        data["checks"] = [dict(data["checks"][0], source_ip="2001:db8:1::10",
                               destination_ip="2001:db8:2::10")]
        flow = evaluate(data)["checks"][0]
        self.assertEqual(flow["observed"], "allow")
        self.assertEqual(flow["forward"]["matched_prefix"], "2001:db8:2::/48")

    def test_invalid_snapshot_fails_closed(self):
        edits = [
            lambda d: d["attachments"][0].update(route_table="unknown"),
            lambda d: d["attachments"][1]["cidrs"].append("10.10.1.0/24"),
            lambda d: d["route_tables"][0]["routes"].append({"cidr": "10.20.0.0/16", "target": "blackhole"}),
            lambda d: d["route_tables"][0]["routes"][0].update(target="unknown"),
            lambda d: d["checks"][0].update(source_ip="10.20.1.10"),
            lambda d: d["checks"][0].update(source_ip="2001:db8:1::10"),
            lambda d: d["checks"][0].update(expected="maybe"),
            lambda d: d["checks"].append(deepcopy(d["checks"][0])),
            lambda d: d["route_tables"][0]["routes"][0].update(cidr="10.20.1.1/16"),
        ]
        for index, edit in enumerate(edits):
            data = snapshot()
            edit(data)
            with self.subTest(case=index), self.assertRaises(ValueError):
                evaluate(data)

    def test_cli_exit_contract(self):
        bad = snapshot()
        bad["route_tables"][1]["routes"] = []
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            for data, code in ((snapshot(), 0), (bad, 1), ({}, 2)):
                path.write_text(json.dumps(data), encoding="utf-8")
                result = subprocess.run([sys.executable, str(SCRIPT), str(path)],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, code, result.stderr)
                if code == 2:
                    self.assertEqual(result.stdout, "")
                    self.assertIn("Invalid route intent", result.stderr)
                else:
                    self.assertIn("checks", json.loads(result.stdout))
