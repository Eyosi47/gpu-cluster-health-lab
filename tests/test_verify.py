"""Test verification orchestration without recursively launching the suites."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify


def result(code=0, stdout=""):
    return subprocess.CompletedProcess([], code, stdout=stdout)


class VerifyTests(unittest.TestCase):
    def call_main(self, args):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = verify.main(args)
        return code, out.getvalue(), err.getvalue()

    @patch.object(verify.subprocess, "run")
    @patch.object(verify.shutil, "which")
    def test_full_mode_runs_all_suites_and_prometheus(self, which, run):
        which.return_value = "/tmp/demo-promtool"
        run.side_effect = [result(stdout="promtool, version 3.5.3 (branch: HEAD)")] + [result()] * 6
        code, out, _ = self.call_main(["--promtool", "demo-promtool"])
        self.assertEqual(code, 0)
        self.assertIn("all Python suites and Prometheus checks", out)
        binary = str(Path(which.return_value).resolve())
        self.assertEqual(run.call_args_list[0].args[0], [binary, "--version"])
        expected = [
            [sys.executable, "-m", "unittest", "discover", "-s", suite, "-v"]
            for suite in ("tests", "infrastructure-telemetry/tests",
                          "network-ipam/tests", "recovery-handoff/tests")
        ] + [
            [binary, "check", "config", "monitoring/prometheus.yml"],
            [binary, "test", "rules", "monitoring/gpu-alerts.test.yml"],
        ]
        self.assertEqual([c.args[0] for c in run.call_args_list[1:]], expected)
        self.assertTrue(all(c.kwargs["cwd"] == verify.ROOT for c in run.call_args_list))

    @patch.object(verify.subprocess, "run")
    @patch.object(verify.shutil, "which")
    def test_python_only_explicitly_skips_prometheus(self, which, run):
        run.return_value = result()
        code, out, _ = self.call_main(["--python-only"])
        self.assertEqual(code, 0)
        self.assertEqual(run.call_count, 4)
        which.assert_not_called()
        self.assertIn("explicitly skipped", out)

    @patch.object(verify.subprocess, "run")
    def test_failed_suite_stops_remaining_checks(self, run):
        run.side_effect = [result(), result(1)]
        code, out, err = self.call_main(["--python-only"])
        self.assertEqual(code, 1)
        self.assertEqual(run.call_count, 2)
        self.assertIn("infrastructure-telemetry/tests", err)
        self.assertNotIn("PASS:", out)

    @patch.object(verify.subprocess, "run")
    @patch.object(verify.shutil, "which", return_value="/tmp/demo-promtool")
    def test_prometheus_config_failure_skips_rule_tests(self, which, run):
        run.side_effect = [result(stdout="promtool, version 3.5.3")] + [result()] * 4 + [result(1)]
        code, out, err = self.call_main([])
        self.assertEqual(code, 1)
        self.assertEqual(run.call_count, 6)
        self.assertIn("Prometheus configuration", err)
        self.assertNotIn("PASS:", out)

    @patch.object(verify.subprocess, "run")
    @patch.object(verify.shutil, "which", return_value=None)
    def test_missing_promtool_fails_before_tests(self, which, run):
        code, out, err = self.call_main([])
        self.assertEqual(code, 2)
        self.assertIn("not found", err)
        self.assertNotIn("PASS:", out)
        run.assert_not_called()

    @patch.object(verify.subprocess, "run", return_value=result(stdout="promtool, version 3.4.0"))
    @patch.object(verify.shutil, "which", return_value="/tmp/demo-promtool")
    def test_wrong_version_fails_before_tests(self, which, run):
        code, out, err = self.call_main([])
        self.assertEqual(code, 2)
        self.assertEqual(run.call_count, 1)
        self.assertIn("Expected promtool 3.5.3", err)
        self.assertNotIn("PASS:", out)

    @patch.object(verify.subprocess, "run", side_effect=OSError("not executable"))
    def test_execution_error_is_not_success(self, run):
        code, out, err = self.call_main(["--python-only"])
        self.assertEqual(code, 2)
        self.assertIn("not executable", err)
        self.assertNotIn("PASS:", out)
