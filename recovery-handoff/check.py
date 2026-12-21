"""Evaluate fictional recovery evidence in dependency order."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys

STEPS = (
    ("backup", "Backup operator", "Provide fresh backup verification evidence."),
    ("restore", "Data operator", "Validate the restored dataset."),
    ("smoke", "Service operator", "Run the application smoke check."),
)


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
        evidence[step] = (timestamp(row.get("at")), result, reference)
    return evidence


def evaluate(evidence, as_of, max_backup_age):
    report = {"as_of": as_of.isoformat(), "status": "ready", "checks": [], "handoff": None}
    previous = None
    for step, owner, action in STEPS:
        row = evidence.get(step)
        record = {"step": step, "reference": row[2] if row else None}
        report["checks"].append(record)
        if report["handoff"] is not None:
            record.update(status="skipped", reason="blocked_by_prerequisite")
            continue
        reason = None
        if row is None:
            reason = "missing_evidence"
        else:
            at, result, _ = row
            if at > as_of:
                reason = "future_evidence"
            elif previous is not None and at < previous:
                reason = "out_of_order"
            elif result == "fail":
                reason = "reported_failure"
            elif step == "backup" and as_of - at > max_backup_age:
                reason = "stale_backup_verification"
        if reason is not None:
            record.update(status="blocked", reason=reason)
            report["status"] = "blocked"
            report["handoff"] = {"step": step, "owner": owner, "reason": reason, "next_action": action}
        else:
            record["status"] = "accepted"
            previous = row[0]
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--as-of", required=True)
    parser.add_argument("--max-backup-age-hours", type=int, default=24)
    args = parser.parse_args(argv)
    try:
        if not 1 <= args.max_backup_age_hours <= 8760:
            raise ValueError("max backup age must be 1–8760 hours")
        as_of = timestamp(args.as_of)
        rows = json.loads(args.evidence.read_text(encoding="utf-8"))
        report = evaluate(parse(rows), as_of, timedelta(hours=args.max_backup_age_hours))
    except (OSError, ValueError, OverflowError) as error:
        print(f"Invalid evidence or options: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "ready" else 1


if __name__ == "__main__":
    sys.exit(main())
