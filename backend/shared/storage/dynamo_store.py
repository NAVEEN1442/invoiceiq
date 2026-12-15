"""AWS DynamoDB and S3 storage adapter for InvoiceIQ Lambda functions."""

from __future__ import annotations

import json
import time
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from shared.review import VersionConflictError
from shared.schemas import BatchRecord, ExportJobRecord, InvoiceRecord


def _to_dynamo_value(obj: Any) -> Any:
    """Recursively convert Pydantic/Python types into DynamoDB-safe types (no floats)."""
    if isinstance(obj, float):
        return Decimal(str(obj))
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: _to_dynamo_value(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [_to_dynamo_value(v) for v in obj]
    return obj


class DynamoBatchStore:
    """Production DynamoDB + S3 persistence for batches, invoices, and Textract jobs."""

    def __init__(
        self,
        *,
        batches_table: str,
        invoices_table: str,
        textract_jobs_table: str,
        documents_bucket: str,
        region_name: str = "us-east-1",
        dynamodb_resource: Any | None = None,
        s3_client: Any | None = None,
    ) -> None:
        ddb = dynamodb_resource or boto3.resource("dynamodb", region_name=region_name)
        self._batches = ddb.Table(batches_table)
        self._invoices = ddb.Table(invoices_table)
        self._jobs = ddb.Table(textract_jobs_table)
        self._s3 = s3_client or boto3.client("s3", region_name=region_name)
        self.documents_bucket = documents_bucket

    # ---- Batches ----

    def create_batch(self, batch: BatchRecord) -> BatchRecord:
        item = _to_dynamo_value(batch.model_dump(mode="python"))
        self._batches.put_item(
            Item=item,
            ConditionExpression="attribute_not_exists(batch_id)",
        )
        return batch

    def save_batch(self, batch: BatchRecord) -> BatchRecord:
        item = _to_dynamo_value(batch.model_dump(mode="python"))
        self._batches.put_item(Item=item)
        return batch

    def get_batch(self, tenant_id: str, batch_id: str) -> BatchRecord | None:
        resp = self._batches.get_item(Key={"tenant_id": tenant_id, "batch_id": batch_id})
        item = resp.get("Item")
        return BatchRecord.model_validate(item) if item else None

    def list_batches(self, tenant_id: str) -> list[BatchRecord]:
        resp = self._batches.query(
            KeyConditionExpression=Key("tenant_id").eq(tenant_id)
        )
        return [
            BatchRecord.model_validate(item)
            for item in resp.get("Items", [])
            if not str(item.get("batch_id", "")).startswith("EXPORT#")
        ]

    # ---- Exports (stored on BatchesTable under SK = EXPORT#<batch_id>#<export_id>) ----

    def save_export(self, tenant_id: str, export_job: ExportJobRecord) -> ExportJobRecord:
        item = _to_dynamo_value(export_job.model_dump(mode="python"))
        item["tenant_id"] = tenant_id
        item["orig_batch_id"] = export_job.batch_id
        item["batch_id"] = f"EXPORT#{export_job.batch_id}#{export_job.export_id}"
        self._batches.put_item(Item=item)
        return export_job

    def list_exports(self, tenant_id: str, batch_id: str) -> list[ExportJobRecord]:
        resp = self._batches.query(
            KeyConditionExpression=Key("tenant_id").eq(tenant_id)
            & Key("batch_id").begins_with(f"EXPORT#{batch_id}#")
        )
        results: list[ExportJobRecord] = []
        for item in resp.get("Items", []):
            normalized = dict(item)
            normalized["batch_id"] = normalized.pop("orig_batch_id", batch_id)
            results.append(ExportJobRecord.model_validate(normalized))
        return results

    def get_export(self, tenant_id: str, export_id: str, *, batch_id: str | None = None) -> ExportJobRecord | None:
        prefix = f"EXPORT#{batch_id}#{export_id}" if batch_id else "EXPORT#"
        resp = self._batches.query(
            KeyConditionExpression=Key("tenant_id").eq(tenant_id)
            & Key("batch_id").begins_with(prefix)
        )
        for item in resp.get("Items", []):
            if item.get("export_id") == export_id:
                normalized = dict(item)
                normalized["batch_id"] = normalized.pop("orig_batch_id", batch_id or "")
                return ExportJobRecord.model_validate(normalized)
        return None

    def increment_batch_counters(
        self,
        tenant_id: str,
        batch_id: str,
        *,
        completed_delta: int = 0,
        failed_delta: int = 0,
        review_required_delta: int = 0,
    ) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        self._batches.update_item(
            Key={"tenant_id": tenant_id, "batch_id": batch_id},
            UpdateExpression=(
                "ADD completed_files :c, failed_files :f, review_required :r "
                "SET updated_at = :u"
            ),
            ExpressionAttributeValues={
                ":c": Decimal(completed_delta),
                ":f": Decimal(failed_delta),
                ":r": Decimal(review_required_delta),
                ":u": now_iso,
            },
        )

    # ---- Invoices ----

    def save_invoice(
        self,
        invoice: InvoiceRecord,
        *,
        expected_version: int | None = None,
    ) -> InvoiceRecord:
        item = _to_dynamo_value(invoice.model_dump(mode="python"))
        kwargs: dict[str, Any] = {"Item": item}
        if expected_version is not None:
            kwargs["ConditionExpression"] = "attribute_exists(invoice_id) AND #v = :expected_v"
            kwargs["ExpressionAttributeNames"] = {"#v": "version"}
            kwargs["ExpressionAttributeValues"] = {":expected_v": Decimal(expected_version)}
        try:
            self._invoices.put_item(**kwargs)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                raise VersionConflictError(
                    f"Optimistic lock failed for {invoice.invoice_id} (expected version {expected_version})"
                ) from exc
            raise
        return invoice

    def list_invoices(self, batch_id: str) -> list[InvoiceRecord]:
        resp = self._invoices.query(
            KeyConditionExpression=Key("batch_id").eq(batch_id)
        )
        return [InvoiceRecord.model_validate(item) for item in resp.get("Items", [])]

    def get_invoice(self, invoice_id: str, *, batch_id: str | None = None) -> InvoiceRecord | None:
        if batch_id:
            resp = self._invoices.get_item(Key={"batch_id": batch_id, "invoice_id": invoice_id})
            item = resp.get("Item")
            return InvoiceRecord.model_validate(item) if item else None

        resp = self._invoices.query(
            IndexName="invoice_id-index",
            KeyConditionExpression=Key("invoice_id").eq(invoice_id),
            Limit=1,
        )
        items = resp.get("Items") or []
        return InvoiceRecord.model_validate(items[0]) if items else None

    # ---- Textract Jobs (with TTL + idempotency claim) ----

    def put_textract_job(
        self,
        *,
        textract_job_id: str,
        tenant_id: str,
        batch_id: str,
        invoice_id: str,
        source_file_key: str,
        source_filename: str,
        task_token: str,
        ttl_seconds: int = 7 * 86400,
    ) -> None:
        now = int(time.time())
        self._jobs.put_item(
            Item={
                "textract_job_id": textract_job_id,
                "tenant_id": tenant_id,
                "batch_id": batch_id,
                "invoice_id": invoice_id,
                "source_file_key": source_file_key,
                "source_filename": source_filename,
                "task_token": task_token,
                "status": "IN_PROGRESS",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "expires_at": Decimal(now + ttl_seconds),
            }
        )

    def claim_textract_job(self, textract_job_id: str, new_status: str) -> dict[str, Any] | None:
        """Atomically transition job from IN_PROGRESS to SUCCEEDED/FAILED to ensure idempotency."""
        try:
            resp = self._jobs.update_item(
                Key={"textract_job_id": textract_job_id},
                UpdateExpression="SET #st = :new_st, completed_at = :ca",
                ConditionExpression="attribute_exists(textract_job_id) AND #st = :in_prog",
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues={
                    ":new_st": new_status,
                    ":in_prog": "IN_PROGRESS",
                    ":ca": datetime.now(timezone.utc).isoformat(),
                },
                ReturnValues="ALL_NEW",
            )
            return dict(resp.get("Attributes") or {})
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return None
            raise

    # ---- S3 Helpers ----

    def create_presigned_upload_url(
        self, object_key: str, content_type: str, expires_in: int = 900
    ) -> str:
        return str(
            self._s3.generate_presigned_url(
                "put_object",
                Params={
                    "Bucket": self.documents_bucket,
                    "Key": object_key,
                    "ContentType": content_type,
                },
                ExpiresIn=expires_in,
            )
        )

    def create_presigned_download_url(self, object_key: str, expires_in: int = 900) -> str:
        return str(
            self._s3.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.documents_bucket, "Key": object_key},
                ExpiresIn=expires_in,
            )
        )

    def put_json_object(self, object_key: str, payload: dict[str, Any]) -> None:
        self._s3.put_object(
            Bucket=self.documents_bucket,
            Key=object_key,
            Body=json.dumps(payload).encode("utf-8"),
            ContentType="application/json",
            ServerSideEncryption="AES256",
        )

    def upload_file(self, local_path: Path, object_key: str, content_type: str) -> None:
        self._s3.upload_file(
            str(local_path),
            self.documents_bucket,
            object_key,
            ExtraArgs={"ContentType": content_type, "ServerSideEncryption": "AES256"},
        )

    def get_object_bytes(self, object_key: str) -> bytes:
        resp = self._s3.get_object(Bucket=self.documents_bucket, Key=object_key)
        return bytes(resp["Body"].read())
