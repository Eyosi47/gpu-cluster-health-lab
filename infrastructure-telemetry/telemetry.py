"""Offline-first incident triage for structured infrastructure logs."""
import argparse
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys

CODES = {
    "DNS_FAILURE": ("DNS resolution failures", "Check resolver reachability and recent DNS changes."),
    "DB_TIMEOUT": ("Database timeouts", "Compare database latency and connection pool saturation."),
    "HTTP_5XX": ("Server-side HTTP errors", "Check upstream health and compare the error window to recent deployments."),
}
LEVELS = {"INFO", "WARN", "ERROR"}
SAFE_SERVICE = re.compile(r"[a-z][a-z0-9-]{0,31}\Z")
SAFE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
MAX_RECORDS = 1000
CLUSTER_WINDOW = timedelta(minutes=5)


def normalize(raw):
    if not isinstance(raw, dict):
        raise ValueError("record is not an object")
    event_id, service, code, level, ts = (
        raw.get(k) for k in ("id", "service", "code", "level", "timestamp")
    )
    if not isinstance(event_id, str) or not SAFE_ID.fullmatch(event_id):
        raise ValueError("invalid record ID")
    if not isinstance(service, str) or not SAFE_SERVICE.fullmatch(service):
        raise ValueError("invalid service label")
    if not isinstance(level, str) or level not in LEVELS or not isinstance(code, str):
        raise ValueError("invalid level or code")
    if not isinstance(ts, str):
        raise ValueError("invalid timestamp")
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timestamp must include a timezone")
    code = code if code in CODES else "UNCLASSIFIED"
    return event_id, service, code, level, dt.astimezone(timezone.utc)


def analyze(records):
    groups, by_key = defaultdict(list), defaultdict(list)
    rejected = duplicates = accepted = unclassified_errors = quarantined = 0
    conflicts = []
    for ordinal, item in enumerate(records, 1):
        if ordinal > MAX_RECORDS:
            raise ValueError(f"input exceeds {MAX_RECORDS} records")
        try:
            event_id, service, code, level, dt = normalize(item)
        except (ValueError, OverflowError):
            rejected += 1
            continue
        key = service, event_id
        by_key[key].append(((code, level, dt), f"E{ordinal:04d}"))

    # Resolve each identity before contributing any evidence to a finding.
    # A contradictory row must not be able to win by arriving first.
    for (service, _), observations in by_key.items():
        fingerprints = {fingerprint for fingerprint, _ in observations}
        if len(fingerprints) > 1:
            quarantined += len(observations)
            conflicts.append({
                "record_count": len(observations),
                "distinct_versions": len(fingerprints),
                "evidence_ids": [label for _, label in observations][:20],
            })
            continue
        duplicates += len(observations) - 1
        accepted += 1
        (code, level, dt), label = observations[0]
        if level == "ERROR" and code in CODES:
            groups[(service, code)].append((dt, label))
        elif level == "ERROR":
            unclassified_errors += 1

    findings = []
    for (service, code), values in sorted(groups.items()):
        values.sort()
        clusters = []
        for observation in values:
            if not clusters or observation[0] - clusters[-1][0][0] > CLUSTER_WINDOW:
                clusters.append([])
            clusters[-1].append(observation)
        for cluster in clusters:
            findings.append({
                "service": service, "code": code, "signal": CODES[code][0],
                "event_count": len(cluster), "first_seen": cluster[0][0].isoformat(),
                "last_seen": cluster[-1][0].isoformat(),
                "evidence_ids": [label for _, label in cluster][:20],
                "next_check": CODES[code][1],
            })
    findings.sort(key=lambda f: (f["first_seen"], f["service"], f["code"]))
    for i, finding in enumerate(findings, 1):
        finding["finding_id"] = f"F{i:04d}"
    return {
        "schema_version": 1, "accepted": accepted, "rejected": rejected,
        "duplicates": duplicates, "unclassified_errors": unclassified_errors,
        "input_status": "degraded" if rejected or conflicts else "complete",
        "quarantined": quarantined, "conflicting_keys": len(conflicts),
        "conflicts": conflicts,
        "findings": findings,
    }


def add_model_ranking(report, invoke):
    """Validate a model ranking; free text and unknown references are rejected."""
    # The model sees only generated labels, known signal codes and numeric counts.
    facts = [{k: f[k] for k in ("finding_id", "code", "event_count")}
             for f in report["findings"][:30]]
    if not facts:
        return {**report, "model_status": "skipped_no_findings", "model_priority": []}
    try:
        result = json.loads(invoke(facts))
        if not isinstance(result, dict) or set(result) != {"priority"}:
            raise ValueError("unexpected model response schema")
        order = result["priority"]
        valid = {f["finding_id"] for f in facts}
        if (not isinstance(order, list) or not order or len(order) > 3
                or any(not isinstance(i, str) or i not in valid for i in order)
                or len(set(order)) != len(order)):
            raise ValueError("invalid model references")
    except (RuntimeError, TypeError, ValueError):
        return {**report, "model_status": "fallback", "model_priority": []}
    return {**report, "model_status": "ranked", "model_priority": order}


def read_lines(stream):
    for line in stream:
        if line.strip():
            try:
                yield json.loads(line)
            except (RecursionError, ValueError):
                yield None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="JSON Lines input")
    args = parser.parse_args()
    try:
        with args.input.open(encoding="utf-8") as stream:
            report = analyze(read_lines(stream))
    except (OSError, ValueError) as exc:
        print(f"Cannot analyze input: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
