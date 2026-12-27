"""Evaluate fictional recovery evidence in dependency order."""
import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys

STEPS = (
    ("backup", "Backup operator", "Provide fresh backup verification evidence."),
    ("restore", "Data operator", "Validate the restored dataset."),
    ("smoke", "Service operator", "Run the application smoke check."),
)


# Identity of the verified backup, the recovery attempt, and the restored data
# must agree across the checkpoints in strict mode.
REQUIRED_IDS = {
    "backup": ("run_id", "backup_id"),
    "restore": ("run_id", "backup_id", "artifact_id"),
    "smoke": ("run_id", "artifact_id"),
}


@dataclass(frozen=True)
class Evidence:
    at: datetime
    result: str
    reference: str
    ids: dict


def require_id(value, field):
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"{field} must be a nonempty string without surrounding whitespace")
    return value


def strict_validate(evidence, expected_run_id):
    require_id(expected_run_id, "expected run ID")
    for step, row in evidence.items():
        for field in REQUIRED_IDS[step]:
            require_id(row.ids.get(field), f"{step}.{field}")


def timestamp(value):
    if not isinstance(value, str) or "T" not in value:
        raise ValueError("timestamp must be an ISO 8601 date-time with an offset")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError("timestamp must include a UTC offset")
    return parsed.astimezone(timezone.utc)


def parse(rows):
    if not isinstance(rows, list):
        raise ValueError("evidence must be a JSON array")
    evidence = {}
    allowed = {step for step, _, _ in STEPS}
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"row {i}: expected an object")
        step = row.get("step")
        if not isinstance(step, str) or step not in allowed or step in evidence:
            raise ValueError(f"row {i}: unknown or duplicate step")
        result, reference = row.get("result"), row.get("reference")
        if result not in ("pass", "fail"):
            raise ValueError(f"row {i}: result must be pass or fail")
        if not isinstance(reference, str) or not reference.strip():
            raise ValueError(f"row {i}: reference must be a nonempty string")
        evidence[step] = Evidence(
            timestamp(row.get("at")), result, reference,
            {field: row.get(field) for field in REQUIRED_IDS[step]},
        )
    return evidence


def identity_mismatch(step, row, evidence, expected_run_id, expected_backup_id=None):
    """Return the first declared identity mismatch within an eligible phase."""
    comparisons = [("run_id", expected_run_id, "run_id_mismatch")]
    if step == "backup" and expected_backup_id is not None:
        comparisons.append(("backup_id", expected_backup_id, "approved_backup_mismatch"))
    elif step == "restore":
        comparisons.append(("backup_id", evidence["backup"].ids["backup_id"], "backup_id_mismatch"))
    elif step == "smoke":
        comparisons.append(("artifact_id", evidence["restore"].ids["artifact_id"], "artifact_id_mismatch"))
    for field, expected, reason in comparisons:
        observed = row.ids[field]
        if observed != expected:
            return {"reason": reason, "field": field, "expected": expected, "observed": observed}
    return None


def evaluate(evidence, as_of, max_backup_age, expected_run_id=None, expected_backup_id=None):
    strict = expected_run_id is not None
    if expected_backup_id is not None:
        if not strict:
            raise ValueError("expected backup ID requires strict run ID")
        require_id(expected_backup_id, "expected backup ID")
    if strict:
        strict_validate(evidence, expected_run_id)
    report = {"as_of": as_of.isoformat(), "status": "ready", "checks": [], "handoff": None}
    if strict:
        report.update(mode="strict", expected_run_id=expected_run_id)
    if expected_backup_id is not None:
        report["expected_backup_id"] = expected_backup_id
    previous = None
    for step, owner, action in STEPS:
        row = evidence.get(step)
        record = {"step": step, "reference": row.reference if row else None}
        if strict and row:
            record["identities"] = row.ids.copy()
        report["checks"].append(record)
        if report["handoff"] is not None:
            record.update(status="skipped", reason="blocked_by_prerequisite")
            continue
        reason = None
        mismatch = None
        if row is None:
            reason = "missing_evidence"
        elif row.at > as_of:
            reason = "future_evidence"
        elif previous is not None and row.at < previous:
            reason = "out_of_order"
        elif row.result == "fail":
            reason = "reported_failure"
        elif step == "backup" and as_of - row.at > max_backup_age:
            reason = "stale_backup_verification"
        elif strict:
            mismatch = identity_mismatch(step, row, evidence, expected_run_id, expected_backup_id)
            if mismatch:
                reason = mismatch["reason"]
                action = f"Recheck {mismatch['field']} and collect evidence for the expected recovery context."
        if reason is not None:
            record.update(status="blocked", reason=reason)
            report["status"] = "blocked"
            report["handoff"] = {"step": step, "owner": owner, "reason": reason, "next_action": action}
            if mismatch:
                record["mismatch"] = mismatch
                report["handoff"]["mismatch"] = mismatch
        else:
            record["status"] = "accepted"
            previous = row.at
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--as-of", required=True)
    parser.add_argument("--max-backup-age-hours", type=int, default=24)
    parser.add_argument("--strict-run-id", metavar="RUN_ID",
                        help="Require matching declared run, backup, and artifact identities.")
    parser.add_argument("--expected-backup-id", metavar="BACKUP_ID",
                        help="Require the independently approved backup ID in strict mode.")
    args = parser.parse_args(argv)
    try:
        if not 1 <= args.max_backup_age_hours <= 8760:
            raise ValueError("max backup age must be 1–8760 hours")
        as_of = timestamp(args.as_of)
        rows = json.loads(args.evidence.read_text(encoding="utf-8"))
        report = evaluate(parse(rows), as_of, timedelta(hours=args.max_backup_age_hours),
                          expected_run_id=args.strict_run_id, expected_backup_id=args.expected_backup_id)
    except (OSError, ValueError, OverflowError) as error:
        print(f"Invalid evidence or options: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "ready" else 1


if __name__ == "__main__":
    sys.exit(main())
