"""CloudWatch Logs -> Lambda -> optional Bedrock -> S3 report."""
import base64
from datetime import datetime, timezone
import gzip
from hashlib import sha256
from io import BytesIO
import json
import os

from telemetry import analyze, add_model_ranking, MAX_RECORDS

MAX_DECOMPRESSED = 2_000_000


def decode_event(event):
    packed = base64.b64decode(event["awslogs"]["data"], validate=True)
    with gzip.GzipFile(fileobj=BytesIO(packed)) as stream:
        raw = stream.read(MAX_DECOMPRESSED + 1)
    if len(raw) > MAX_DECOMPRESSED:
        raise ValueError("CloudWatch payload exceeds demo size limit")
    return json.loads(raw)


def make_record(event):
    try:
        message = json.loads(event["message"])
        dt = datetime.fromtimestamp(event["timestamp"] / 1000, tz=timezone.utc)
        return {**message, "id": event["id"], "timestamp": dt.isoformat()}
    except (AttributeError, KeyError, OSError, OverflowError, RecursionError, TypeError, ValueError):
        return None


def bedrock_rank(client, model_id, facts):
    prompt = ('Rank up to three findings for human review. Return only JSON '
              'with exactly one field, "priority", an array of distinct finding_id values. '
              'Do not claim a root cause. Findings: ' + json.dumps(facts))
    response = client.converse(
        modelId=model_id, messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"maxTokens": 150, "temperature": 0},
    )
    try:
        if response.get("stopReason") != "end_turn":
            raise ValueError("incomplete model answer")
        return "".join(block.get("text", "") for block in response["output"]["message"]["content"])
    except (AttributeError, KeyError, TypeError) as exc:
        raise ValueError("invalid model envelope") from exc


def handle(event, s3, bucket, ranker=None):
    batch = decode_event(event)
    if batch.get("messageType") == "CONTROL_MESSAGE":
        return {"status": "ignored_control"}
    if batch.get("messageType") != "DATA_MESSAGE" or not isinstance(batch.get("logEvents"), list):
        raise ValueError("unsupported CloudWatch event")
    events = batch["logEvents"]
    if len(events) > MAX_RECORDS:
        raise ValueError("CloudWatch batch exceeds demo record limit")
    report = analyze(make_record(log) for log in events)
    if ranker is not None:
        report = add_model_ranking(report, ranker)
    # Identical envelope on retry uses the same object key; this is not exactly-once delivery.
    digest = sha256(event["awslogs"]["data"].encode("ascii")).hexdigest()
    key = f"telemetry-reports/{digest}.json"
    s3.put_object(Bucket=bucket, Key=key, Body=json.dumps(report).encode("utf-8"),
                  ContentType="application/json", ServerSideEncryption="AES256")
    return {
        "status": "stored", "key": key, "finding_count": len(report["findings"]),
        "input_status": report["input_status"], "conflicting_keys": report["conflicting_keys"],
        "quarantined": report["quarantined"],
    }


def handler(event, context):
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError

    model_id = os.getenv("BEDROCK_MODEL_ID")
    if model_id:
        client = boto3.client("bedrock-runtime")

        def rank(facts):
            try:
                return bedrock_rank(client, model_id, facts)
            except (BotoCoreError, ClientError) as exc:
                raise RuntimeError("Bedrock unavailable") from exc
    else:
        rank = None
    return handle(event, boto3.client("s3"), os.environ["REPORT_BUCKET"], rank)
