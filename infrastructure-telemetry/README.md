# Infrastructure Telemetry & Incident Analysis

A Python triage pipeline that turns structured infrastructure events into a JSON incident report. It groups repeated error signals into bounded five-minute windows and recommends an investigation step without treating correlation as root cause.

## Run the demo

Python 3.10+ is the only local requirement.

```sh
python3 telemetry.py examples/demo.jsonl
python3 -m unittest discover -s tests -v
```

The synthetic sample yields **two findings**: two gateway DNS failures and one API database timeout. The report also counts one duplicate, one malformed record, and one unclassified error. See the [expected output](examples/demo-report.json).

## Design

1. Validate and normalize timestamps to UTC. Compare normalized records by service and event ID within the batch; accept ordinary replays once and quarantine conflicting IDs.
2. Group known error codes by service within a five-minute window starting at the first matching observation. Report counts, time ranges, batch-local evidence labels, and a concrete next check.
3. Optionally ask Bedrock to rank up to three finding IDs. It sees only generated IDs, allowlisted codes, and counts, never log messages or service names. Reject unknown or repeated references and malformed responses; the deterministic report remains available.
4. For AWS, the Lambda adapter decodes CloudWatch's compressed subscription payload and stores the report as encrypted JSON in S3. Identical input envelopes reuse the same object key. There is no automatic remediation.

## When event identities disagree

```sh
python3 telemetry.py examples/conflicting-id.jsonl
```

The fictional gateway INFO and ERROR records claim the same event identity.
Neither row is trusted for incident findings, regardless of arrival order.
The unrelated API timeout remains available; its equivalent-timezone replay
counts as one duplicate. See the [expected result](examples/conflicting-id-report.json).

The report adds `input_status` (degraded when any row is malformed or any
identity conflicts; otherwise complete for the supplied batch),
`conflicting_keys`, `quarantined`, and `conflicts`. Each conflict includes
the number of rows, number of distinct normalized versions, and up to 20
batch-local evidence labels, not raw IDs or log messages.

A version is the normalized level, allowlisted code (or UNCLASSIFIED), and
UTC timestamp for the same service/event ID. Unmodeled raw fields and
distinct unknown codes collapsed to UNCLASSIFIED are not compared. Malformed
rows count as rejected; only valid rows participate in identity comparison.
For each valid nonconflicting key, one accepted record contributes to
findings, and subsequent normalized replays count as duplicates. **All**
rows of a conflicting key, including any repeats, count as quarantined
instead. Accepted + duplicates + rejected + quarantined equals the number
of supplied records. Unclassified errors count only accepted records.

The CLI retains exit 0 for a generated report, even when degraded; inspect
`input_status` rather than interpreting exit 0 as clean evidence. Fatal
input errors (such as exceeding 1,000 records) still exit 2. The optional
model ranks only valid, nonconflicting findings. The Lambda adapter also
returns input status and conflict counts along with its stored-report status.
This is batch-local evidence handling, not proof the upstream log stream
is complete, authentic, or delivered exactly once.

## Optional AWS integration

The core demo does not need an AWS account. To try the adapter in an approved sandbox, package `aws_adapter.py` and `telemetry.py` together, use the handler `aws_adapter.handler`, and set `REPORT_BUCKET` to a private test bucket. Configure a subscription on a **test** CloudWatch Logs group, not the function's own log group. The Lambda role needs permission to write only to the selected bucket's `telemetry-reports/` prefix. Leave `BEDROCK_MODEL_ID` unset to skip model calls; if using it, choose a Converse-compatible model available in the region and scope `bedrock:InvokeModel` to the appropriate model or inference profile. Keep S3 public access blocked and choose a retention policy appropriate for the data.

Emit JSON log messages containing `service`, `level`, and `code`. The adapter takes event ID and epoch-millisecond timestamp from the CloudWatch envelope. Sample categories: `DNS_FAILURE`, `DB_TIMEOUT`, and `HTTP_5XX`.

**Validation:** Offline CLI and mocked CloudWatch, Bedrock, and S3 calls. No live AWS resources were provisioned. The model ranks findings; it does not establish causation. Batch-level deduplication is not cross-batch correlation or exactly-once delivery.

References: [CloudWatch Logs subscription filters](https://docs.aws.amazon.com/AmazonCloudWatch/latest/logs/SubscriptionFilters.html) · [Bedrock Converse API](https://docs.aws.amazon.com/bedrock/latest/userguide/conversation-inference.html)
