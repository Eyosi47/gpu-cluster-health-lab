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


class ConnectedScopeTests(unittest.TestCase):
    def report(self, expected, observed, pairs):
        return reconcile(parse(expected), parse(observed), connected_scopes=pairs)

    def test_same_cidr_is_allowed_when_scopes_not_connected(self):
        rows = [item("network", "10.0.0.0/16", "prod"),
                item("network", "10.0.0.0/16", "lab")]
        self.assertEqual(self.report(rows, rows, [])["status"], "clean")

    def test_connecting_scopes_flags_only_top_level_overlap(self):
        rows = [item("network", "10.0.0.0/16", "prod"),
                item("subnet", "10.0.1.0/24", "prod", parent="network"),
                item("network", "10.0.1.0/24", "lab")]
        report = self.report(rows, list(reversed(rows)), [["prod", "lab"]])
        self.assertEqual(report["connected_scope_pairs"], [["lab", "prod"]])
        self.assertEqual([(x["type"], x["inventory"]) for x in report["findings"]],
                         [("connected_scope_overlap", "expected"),
                          ("connected_scope_overlap", "observed")])
        self.assertEqual(report["findings"][0]["allocations"], [
            {"scope": "lab", "resource": "network", "cidr": "10.0.1.0/24"},
            {"scope": "prod", "resource": "network", "cidr": "10.0.0.0/16"},
        ])

    def test_new_overlap_only_in_observed(self):
        planned = [item("a", "10.0.0.0/16", "lab"),
                   item("b", "10.1.0.0/16", "prod")]
        observed = [planned[0], item("b", "10.0.0.0/16", "prod")]
        report = self.report(planned, observed, [["lab", "prod"]])
        self.assertEqual([(x["type"], x.get("inventory")) for x in report["findings"]],
                         [("changed", None), ("connected_scope_overlap", "observed")])

    def test_pairwise_intent_does_not_infer_transitive_routing(self):
        rows = [item("a", "10.0.0.0/16", "a"),
                item("b", "10.1.0.0/16", "b"),
                item("c", "10.0.0.0/16", "c")]
        self.assertEqual(self.report(rows, rows, [["a", "b"], ["b", "c"]])["status"], "clean")
        self.assertEqual(self.report(rows, rows, [["a", "c"]])["status"], "review")

    def test_ipv6_compared_separately(self):
        rows = [item("v6a", "2001:db8::/32", "a"),
                item("v6b", "2001:db8:1::/48", "b"),
                item("v4", "10.0.0.0/8", "b")]
        self.assertEqual(len(self.report(rows, rows, [["a", "b"]])["findings"]), 2)

    def test_unknown_duplicate_self_and_malformed_connections(self):
        rows = [item("a", "10.0.0.0/16", "a"), item("b", "10.1.0.0/16", "b")]
        for pairs in ({}, ["a"], [["a", "missing"]], [["a", "a"]],
                      [["a", "b"], ["b", "a"]], [["a", 1]], [["", "a"]]):
            with self.subTest(pairs=pairs), self.assertRaises(ValueError):
                self.report(rows, rows, pairs)

    def test_cli_connection_file_and_invalid_input(self):
        rows = [item("a", "10.0.0.0/16", "a"), item("b", "10.0.0.0/16", "b")]
        with tempfile.TemporaryDirectory() as folder:
            inventory = Path(folder) / "inventory.json"
            connections = Path(folder) / "connections.json"
            inventory.write_text(json.dumps(rows))
            for content, code in (("[]", 0), ('[["b","a"]]', 1), ("null", 2), ("{", 2)):
                connections.write_text(content)
                result = subprocess.run(
                    [sys.executable, str(SCRIPT), str(inventory), str(inventory),
                     "--connected-scopes", str(connections)], capture_output=True, text=True)
                with self.subTest(content=content):
                    self.assertEqual(result.returncode, code, result.stderr)
                    if code == 2:
                        self.assertEqual(result.stdout, "")
                        self.assertIn(connections.name, result.stderr)
                    else:
                        self.assertIn("connected_scope_pairs", json.loads(result.stdout))


if __name__ == "__main__":
    unittest.main()
