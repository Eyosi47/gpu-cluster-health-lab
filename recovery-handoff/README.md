# Recovery handoff checker

A green smoke test does not prove the right data was restored. This offline
Python 3.10+ lab reads fictional evidence and names the first blocked step,
its follow-up owner, and the next action. No dependencies or cloud account.

From the repository root:

```sh
python3 recovery-handoff/check.py recovery-handoff/examples/ready.json --as-of 2026-12-21T14:00:00Z
python3 recovery-handoff/check.py recovery-handoff/examples/stale.json --as-of 2026-12-21T14:00:00Z
python3 recovery-handoff/check.py recovery-handoff/examples/out-of-order.json --as-of 2026-12-21T14:00:00Z
python3 -m unittest discover -s recovery-handoff/tests -v
```

The ready fixture exits 0. The stale and out-of-order fixtures exit 1 and show
where to resume. Invalid input exits 2 with no partial JSON report.

Each row supplies a step, an offset-aware timestamp, a pass/fail result, and
an evidence reference. The gate checks backup verification, restored dataset
validation, then application smoke, regardless of row order. Checkpoint times
must be nondecreasing and no later than the assessment time. Backup
verification must be no more than 24 hours old by default; configure the
window with `--max-backup-age-hours`. Later checks cannot clear an earlier
blocker, even if their recorded result says pass.

The checker evaluates declared evidence. It does not verify references,
measure recovery point or recovery time, restore backups, or certify
production readiness.
