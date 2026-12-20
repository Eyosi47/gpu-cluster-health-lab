import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "reconcile.py"
sys.path.insert(0, str(SCRIPT.parent))
from reconcile import parse, reconcile


def item(resource, cidr, scope="prod", parent=None):
    return dict(resource=resource, cidr=cidr, scope=scope, parent=parent)


class ReconcileTests(unittest.TestCase):
    def report(self, expected, observed):
        return reconcile(parse(expected), parse(observed))

    def test_drift_types(self):
        report = self.report(
            [item("moved", "10.0.0.0/24"), item("missing", "10.1.0.0/24")],
            [item("moved", "10.2.0.0/24"), item("new", "10.3.0.0/24")],
        )
        self.assertEqual([x["type"] for x in report["findings"]], ["missing", "changed", "unexpected"])

    def test_parent_change_is_drift(self):
        parents = [item("a", "10.0.0.0/16"), item("b", "10.1.0.0/16")]
        rows = parents + [item("subnet", "10.0.0.0/24", parent="a")]
        observed = parents + [item("subnet", "10.0.0.0/24", parent="b")]
        self.assertEqual([x["type"] for x in self.report(rows, observed)["findings"]],
                         ["changed", "invalid_parent"])

    def test_containment_and_isolated_scope_reuse_are_clean(self):
        rows = [item("vpc", "10.0.0.0/16"), item("a", "10.0.0.0/24", parent="vpc"),
                item("b", "10.0.1.0/24", parent="vpc"), item("other", "10.0.0.0/16", "lab")]
        self.assertEqual(self.report(rows, list(reversed(rows)))["status"], "clean")

    def test_sibling_overlap_detected_even_without_drift(self):
        rows = [item("vpc", "10.0.0.0/16"), item("a", "10.0.0.0/24", parent="vpc"),
                item("b", "10.0.0.128/25", parent="vpc")]
        findings = self.report(rows, rows)["findings"]
        self.assertEqual([(x["type"], x["inventory"]) for x in findings],
                         [("overlap", "expected"), ("overlap", "observed")])
        self.assertEqual(findings[0]["resources"], ["a", "b"])

    def test_ipv6_root_overlap(self):
        rows = [item("root", "2001:db8::/32"), item("peer", "2001:db8:1::/48")]
        self.assertEqual(self.report([], rows)["findings"][-1]["type"], "overlap")

    def test_missing_parent_in_same_scope(self):
        rows = [item("vpc", "10.0.0.0/16", "lab"), item("a", "10.0.0.0/24", parent="vpc")]
        self.assertEqual(self.report([], rows)["findings"][-1]["type"], "invalid_parent")

    def test_malformed_inventories(self):
        for rows in ({}, [item("x", "10.0.0.1/24")], [item("x", "10.0.0.1")],
                     [item("x", "10.0.0.0/24")] * 2):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                parse(rows)

    def test_cli_exit_codes_and_no_partial_output(self):
        with tempfile.TemporaryDirectory() as folder:
            planned = Path(folder) / "planned.json"
            live = Path(folder) / "observed.json"
            planned.write_text("[]")
            for data, code in (("[]", 0), (json.dumps([item("x", "10.0.0.0/24")]), 1), ("{", 2)):
                live.write_text(data)
                with self.subTest(code=code):
                    result = subprocess.run([sys.executable, str(SCRIPT), str(planned), str(live)],
                                            capture_output=True, text=True)
                    self.assertEqual(result.returncode, code, result.stderr)
                    if code == 2:
                        self.assertEqual(result.stdout, "")
                        self.assertIn(live.name, result.stderr)
                    else:
                        self.assertIn("status", json.loads(result.stdout))


if __name__ == "__main__":
    unittest.main()
