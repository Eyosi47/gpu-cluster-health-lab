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


def identified_evidence():
    rows = evidence()
    for row in rows:
        row["run_id"] = "demo-run-a"
    rows[0]["backup_id"] = "demo-backup-a"
    rows[1].update(backup_id="demo-backup-a", artifact_id="demo-restore-a")
    rows[2]["artifact_id"] = "demo-restore-a"
    return rows


class StrictIdentityTests(unittest.TestCase):
    def report(self, rows, run_id="demo-run-a"):
        return evaluate(parse(rows), timestamp(NOW), timedelta(hours=24), expected_run_id=run_id)

    def test_matching_run_backup_and_artifact(self):
        report = self.report(identified_evidence()[::-1])
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["mode"], "strict")
        self.assertEqual(report["expected_run_id"], "demo-run-a")
        self.assertEqual(report["checks"][2]["identities"]["artifact_id"], "demo-restore-a")

    def test_passing_rows_from_different_runs_block_restore(self):
        rows = identified_evidence()
        rows[1]["run_id"] = "demo-run-b"
        rows[2]["run_id"] = "demo-run-b"
        report = self.report(rows)
        self.assertEqual(report["handoff"]["step"], "restore")
        self.assertEqual(report["handoff"]["owner"], "Data operator")
        self.assertEqual(report["handoff"]["reason"], "run_id_mismatch")
        self.assertEqual(report["handoff"]["mismatch"]["expected"], "demo-run-a")
        self.assertEqual(report["handoff"]["mismatch"]["observed"], "demo-run-b")
        self.assertEqual(report["checks"][2]["status"], "skipped")
        # Basic mode is retained for the old timestamp-only demo.
        self.assertEqual(evaluate(parse(rows), timestamp(NOW), timedelta(hours=24))["status"], "ready")

    def test_restore_from_wrong_backup(self):
        rows = identified_evidence()
        rows[1]["backup_id"] = "demo-backup-b"
        report = self.report(rows)
        self.assertEqual(report["handoff"]["reason"], "backup_id_mismatch")
        self.assertEqual(report["checks"][2]["status"], "skipped")

    def test_passing_smoke_on_wrong_restored_artifact(self):
        rows = identified_evidence()
        rows[2]["artifact_id"] = "demo-restore-b"
        report = self.report(rows)
        self.assertEqual(report["handoff"]["reason"], "artifact_id_mismatch")
        self.assertEqual(report["handoff"]["owner"], "Service operator")
        self.assertEqual(report["handoff"]["mismatch"]["field"], "artifact_id")

    def test_requested_run_must_match_first_checkpoint(self):
        report = self.report(identified_evidence(), run_id="other-run")
        self.assertEqual(report["handoff"]["step"], "backup")
        self.assertEqual(report["checks"][1]["status"], "skipped")

    def test_missing_checkpoint_is_blocked_not_invalid(self):
        report = self.report(identified_evidence()[:2])
        self.assertEqual(report["handoff"]["reason"], "missing_evidence")
        self.assertEqual(report["handoff"]["step"], "smoke")

    def test_strict_id_requirements_do_not_fall_back(self):
        for index, field in ((0, "run_id"), (0, "backup_id"), (1, "backup_id"),
                             (1, "artifact_id"), (2, "artifact_id")):
            for value in (None, "", 123, " whitespace "):
                rows = identified_evidence()
                rows[index][field] = value
                with self.subTest(index=index, field=field, value=value), self.assertRaises(ValueError):
                    self.report(rows)

    def test_all_present_rows_validated_even_after_blocker(self):
        rows = identified_evidence()
        rows[0]["result"] = "fail"
        del rows[2]["artifact_id"]
        with self.assertRaises(ValueError):
            self.report(rows)

    def test_matching_ids_do_not_override_freshness(self):
        rows = identified_evidence()
        rows[0]["at"] = "2026-12-20T11:00:00Z"
        self.assertEqual(self.report(rows)["handoff"]["reason"], "stale_backup_verification")

    def test_strict_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "evidence.json"
            wrong = identified_evidence()
            wrong[-1]["artifact_id"] = "wrong"
            for rows, run_id, code in [(identified_evidence(), "demo-run-a", 0),
                                       (wrong, "demo-run-a", 1),
                                       (evidence(), "demo-run-a", 2),
                                       (identified_evidence(), "", 2)]:
                file.write_text(json.dumps(rows), encoding="utf-8")
                with self.subTest(code=code, run_id=run_id):
                    result = subprocess.run(
                        [sys.executable, str(SCRIPT), str(file), "--as-of", NOW, "--strict-run-id", run_id],
                        capture_output=True, text=True)
                    self.assertEqual(result.returncode, code, result.stderr)
                    if code == 2:
                        self.assertEqual(result.stdout, "")
                        self.assertIn("Invalid evidence", result.stderr)
                    else:
                        self.assertEqual(json.loads(result.stdout)["mode"], "strict")


class ApprovedBackupTests(unittest.TestCase):
    def report(self, rows, backup_id="demo-backup-a", run_id="demo-run-a"):
        return evaluate(parse(rows), timestamp(NOW), timedelta(hours=24),
                        expected_run_id=run_id, expected_backup_id=backup_id)

    def test_approved_backup_and_consistent_evidence_pass(self):
        report = self.report(identified_evidence())
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["expected_backup_id"], "demo-backup-a")

    def test_consistent_wrong_backup_blocks_at_backup(self):
        rows = identified_evidence()
        rows[0]["backup_id"] = rows[1]["backup_id"] = "demo-backup-b"
        report = self.report(rows)
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["handoff"]["step"], "backup")
        self.assertEqual(report["handoff"]["owner"], "Backup operator")
        self.assertEqual(report["handoff"]["mismatch"], {
            "reason": "approved_backup_mismatch", "field": "backup_id",
            "expected": "demo-backup-a", "observed": "demo-backup-b",
        })
        self.assertEqual([row["status"] for row in report["checks"]],
                         ["blocked", "skipped", "skipped"])
        # Opt-in: legacy strict mode checks consistency only.
        old = evaluate(parse(rows), timestamp(NOW), timedelta(hours=24),
                       expected_run_id="demo-run-a")
        self.assertEqual(old["status"], "ready")
        self.assertNotIn("expected_backup_id", old)

    def test_approved_backup_does_not_override_restore_mismatch(self):
        rows = identified_evidence()
        rows[1]["backup_id"] = "demo-backup-b"
        result = self.report(rows)
        self.assertEqual(result["handoff"]["step"], "restore")
        self.assertEqual(result["handoff"]["reason"], "backup_id_mismatch")

    def test_missing_checkpoint_remains_blocked(self):
        report = self.report(identified_evidence()[1:])
        self.assertEqual(report["handoff"]["reason"], "missing_evidence")
        self.assertEqual(report["handoff"]["step"], "backup")

    def test_malformed_later_row_fails_closed(self):
        rows = identified_evidence()
        rows[0]["backup_id"] = "demo-backup-b"
        del rows[2]["artifact_id"]
        with self.assertRaises(ValueError):
            self.report(rows)

    def test_invalid_expected_backup_or_missing_strict_run(self):
        for bad_id in ("", " padded ", 123):
            with self.subTest(bad_id=bad_id), self.assertRaises(ValueError):
                self.report(identified_evidence(), backup_id=bad_id)
        with self.assertRaises(ValueError):
            self.report(identified_evidence(), run_id=None)

    def test_freshness_and_reported_failure_take_precedence(self):
        rows = identified_evidence()
        rows[0]["backup_id"] = "demo-backup-b"
        rows[0]["at"] = "2026-12-20T10:00:00Z"
        self.assertEqual(self.report(rows)["handoff"]["reason"], "stale_backup_verification")
        rows[0]["result"] = "fail"
        self.assertEqual(self.report(rows)["handoff"]["reason"], "reported_failure")

    def test_approved_backup_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "evidence.json"
            path.write_text(json.dumps(identified_evidence()), encoding="utf-8")
            for options, code in [
                (["--strict-run-id", "demo-run-a", "--expected-backup-id", "demo-backup-a"], 0),
                (["--strict-run-id", "demo-run-a", "--expected-backup-id", "demo-backup-b"], 1),
                (["--strict-run-id", "demo-run-a", "--expected-backup-id", ""], 2),
                (["--expected-backup-id", "demo-backup-a"], 2),
            ]:
                with self.subTest(options=options):
                    result = subprocess.run(
                        [sys.executable, str(SCRIPT), str(path), "--as-of", NOW, *options],
                        capture_output=True, text=True)
                    self.assertEqual(result.returncode, code, result.stderr)
                    if code == 2:
                        self.assertEqual(result.stdout, "")
                        self.assertIn("Invalid evidence or options", result.stderr)
                    else:
                        report = json.loads(result.stdout)
                        self.assertEqual(report["expected_backup_id"], options[-1])
                        self.assertEqual(report["status"], "ready" if code == 0 else "blocked")
