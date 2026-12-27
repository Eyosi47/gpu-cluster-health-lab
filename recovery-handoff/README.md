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

## Strict mode: check evidence identity, not just time

Basic mode (above) checks freshness, order, and reported results only.
Passing evidence can still refer to the wrong recovery. Use strict mode when
the caller knows the intended recovery run ID and the evidence includes:

| Step | Required IDs in addition to the basic fields |
| --- | --- |
| Backup | `run_id`, `backup_id` |
| Restore | `run_id`, `backup_id`, `artifact_id` |
| Smoke | `run_id`, `artifact_id` |

The expected run ID is supplied by the caller, not inferred from the evidence.
All present rows must have nonempty string IDs. The restore must declare the
same backup ID as the accepted backup check, and the smoke result must declare
the same artifact ID as the accepted restore check.

```sh
python3 recovery-handoff/check.py recovery-handoff/examples/strict-ready.json --as-of 2026-12-21T14:00:00Z --strict-run-id demo-run-a
python3 recovery-handoff/check.py recovery-handoff/examples/strict-mixed-run.json --as-of 2026-12-21T14:00:00Z --strict-run-id demo-run-a
python3 recovery-handoff/check.py recovery-handoff/examples/strict-wrong-artifact.json --as-of 2026-12-21T14:00:00Z --strict-run-id demo-run-a
```

The first exits 0. The other two exit 1 despite all three evidence rows
reporting pass. The first blocker identifies the mismatch, expected and
observed IDs, owner, and next action. Missing whole checkpoints are blocked;
if a present row is missing an ID or has a malformed ID, strict mode instead
exits 2, including malformed rows after an earlier failed check. Strict mode
does not silently revert to the basic format.

These are fictional identifiers and declared consistency checks, not
authentication, backup integrity verification, or proof that any disaster
recovery took place.

## Check the approved backup, not just consistent evidence

Even strict mode can accept a mutually consistent backup and restore pair
that references the wrong source. When the recovery plan specifies a backup
ID, supply it separately using `--expected-backup-id` with `--strict-run-id`.
Do not derive the expected value from the evidence under review.

```sh
python3 recovery-handoff/check.py recovery-handoff/examples/strict-ready.json --as-of 2026-12-21T14:00:00Z --strict-run-id demo-run-a --expected-backup-id demo-backup-a
python3 recovery-handoff/check.py recovery-handoff/examples/strict-unapproved-backup.json --as-of 2026-12-21T14:00:00Z --strict-run-id demo-run-a --expected-backup-id demo-backup-a
```

The first exits 0. The second has three passing, internally consistent
checkpoints but exits 1 at the backup step: `approved_backup_mismatch`.
The handoff identifies the Backup operator and records the expected and
observed IDs; restore and smoke checks remain skipped. Omitting
`--expected-backup-id` retains the prior strict consistency behavior.
Supplying a blank ID or using this option without strict mode exits 2.

This is a comparison of declared identifiers with an independently supplied
expectation, not a check of backup contents, signatures, or authenticity.
