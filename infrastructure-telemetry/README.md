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

1. Validate and normalize timestamps to UTC. Deduplicate by service and event ID within the batch.
2. Group known error codes by service within a five-minute window starting at the first matching observation. Report counts, time ranges, batch-local evidence labels, and a concrete next check.
3. Optionally ask Bedrock to rank up to three finding IDs. It sees only generated IDs, allowlisted codes, and counts, never log messages or service names. Reject unknown or repeated references and malformed responses; the deterministic report remains available.
4. For AWS, the Lambda adapter decodes CloudWatch's compressed subscription payload and stores the report as encrypted JSON in S3. Identical input envelopes reuse the same object key. There is no automatic remediation.

## Optional AWS integration

The core demo does not need an AWS account. To try the adapter in an approved sandbox, package `aws_adapter.py` and `telemetry.py` together, use the handler `aws_adapter.handler`, and set `REPORT_BUCKET` to a private test bucket. Configure a subscription on a **test** CloudWatch Logs group, not the function's own log group. The Lambda role needs permission to write only to the selected bucket's `telemetry-reports/` prefix. Leave `BEDROCK_MODEL_ID` unset to skip model calls; if using it, choose a Converse-compatible model available in the region and scope `bedrock:InvokeModel` to the appropriate model or inference profile. Keep S3 public access blocked and choose a retention policy appropriate for the data.

Emit JSON log messages containing `service`, `level`, and `code`. The adapter takes event ID and epoch-millisecond timestamp from the CloudWatch envelope. Sample categories: `DNS_FAILURE`, `DB_TIMEOUT`, and `HTTP_5XX`.

**Validation:** Offline CLI and mocked CloudWatch, Bedrock, and S3 calls. No live AWS resources were provisioned. The model ranks findings; it does not establish causation. Batch-level deduplication is not cross-batch correlation or exactly-once delivery.

References: [CloudWatch Logs subscription filters](https://docs.aws.amazon.com/AmazonCloudWatch/latest/logs/SubscriptionFilters.html) · [Bedrock Converse API](https://docs.aws.amazon.com/bedrock/latest/userguide/conversation-inference.html)
