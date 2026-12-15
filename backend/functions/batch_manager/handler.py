"""Lambda handler for Batch Management, Upload URLs, Processing Kickoff, and Batch Finalization."""

from __future__ import annotations

import json
import mimetypes
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import boto3

from functions.common import (
    build_store_from_env,
    get_tenant_id,
    json_response,
    parse_json_body,
)
from shared.calculations import detect_duplicates, summarize_exceptions
from shared.config import get_settings
from shared.extraction.pipeline import SUPPORTED_EXTENSIONS
from shared.schemas import BatchRecord, BatchStatus, InvoiceRecord, InvoiceStatus


def _finalize_batch_step(event: dict[str, Any], store: Any) -> dict[str, Any]:
    """Step Functions finalizer: runs batch-wide duplicate checks and computes final batch status."""
    tenant_id = event["tenant_id"]
    batch_id = event["batch_id"]
    batch = store.get_batch(tenant_id, batch_id)
    if not batch:
        return {"status": "NOT_FOUND", "batch_id": batch_id}

    invoices = store.list_invoices(batch_id)
    detect_duplicates(invoices)
    for inv in invoices:
        if inv.is_duplicate:
            store.save_invoice(inv)

    completed = sum(1 for inv in invoices if inv.status != InvoiceStatus.FAILED)
    failed = sum(1 for inv in invoices if inv.status == InvoiceStatus.FAILED)
    review_req = sum(1 for inv in invoices if inv.status in (InvoiceStatus.REVIEW_REQUIRED, InvoiceStatus.FAILED))

    batch.completed_files = completed
    batch.failed_files = failed
    batch.review_required = review_req
    batch.status = BatchStatus.PARTIALLY_FAILED if failed > 0 else BatchStatus.REVIEW_PENDING
    batch.updated_at = datetime.now(timezone.utc)
    store.save_batch(batch)
    return batch.model_dump(mode="json")


def lambda_handler(
    event: dict[str, Any],
    context: Any = None,
    *,
    store: Any | None = None,
    sfn_client: Any | None = None,
) -> dict[str, Any]:
    store = store or build_store_from_env()
    cfg = get_settings()

    # Direct Step Functions invocation for batch finalization
    if event.get("action") == "finalize_batch":
        return _finalize_batch_step(event, store)

    tenant_id = get_tenant_id(event)
    req_ctx = event.get("requestContext") or {}
    http = req_ctx.get("http") or {}
    method = (http.get("method") or event.get("httpMethod") or "GET").upper()
    path = http.get("path") or event.get("rawPath") or event.get("path") or ""
    path_params = event.get("pathParameters") or {}

    # POST /api/v1/batches
    if method == "POST" and path.endswith("/batches"):
        body = parse_json_body(event)
        batch_name = str(body.get("batch_name") or "").strip()
        expected_files = int(body.get("expected_files") or 0)
        if not batch_name or not (1 <= expected_files <= cfg.max_batch_size):
            return json_response(400, {"error": f"batch_name required and expected_files must be 1..{cfg.max_batch_size}"})

        batch_id = body.get("batch_id") or f"BATCH-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        now = datetime.now(timezone.utc)
        batch = BatchRecord(
            tenant_id=tenant_id,
            batch_id=batch_id,
            batch_name=batch_name,
            total_files=expected_files,
            status=BatchStatus.UPLOADING,
            created_at=now,
            updated_at=now,
        )
        store.create_batch(batch)
        return json_response(201, batch.model_dump(mode="json"))

    # GET /api/v1/batches
    if method == "GET" and path.endswith("/batches"):
        batches = store.list_batches(tenant_id)
        return json_response(200, [b.model_dump(mode="json") for b in batches])

    # GET /api/v1/invoices/{invoiceId}/source
    if method == "GET" and path.endswith("/source") and "/invoices/" in path:
        invoice_id = path_params.get("invoiceId") or path.rstrip("/").split("/")[-2]
        inv = store.get_invoice(invoice_id)
        if not inv or not store.get_batch(tenant_id, inv.batch_id):
            return json_response(404, {"error": "Invoice not found"})
        source_url = store.create_presigned_download_url(
            inv.source_file_key, expires_in=cfg.presigned_url_ttl_seconds
        )
        content_type = mimetypes.guess_type(inv.source_filename)[0] or "application/octet-stream"
        return json_response(
            200,
            {
                "invoice_id": inv.invoice_id,
                "filename": inv.source_filename,
                "content_type": content_type,
                "source_url": source_url,
            },
        )

    # GET /api/v1/invoices/{invoiceId}
    if method == "GET" and "/invoices/" in path and "/batches/" not in path:
        invoice_id = path_params.get("invoiceId") or path.rstrip("/").split("/")[-1]
        inv = store.get_invoice(invoice_id)
        if not inv or not store.get_batch(tenant_id, inv.batch_id):
            return json_response(404, {"error": "Invoice not found"})
        return json_response(200, inv.model_dump(mode="json"))

    batch_id = path_params.get("batchId") or path_params.get("id")
    if not batch_id:
        return json_response(400, {"error": "Missing batchId"})

    batch = store.get_batch(tenant_id, batch_id)
    if not batch:
        return json_response(404, {"error": "Batch not found"})

    # POST /api/v1/batches/{batchId}/uploads
    if method == "POST" and path.endswith("/uploads"):
        body = parse_json_body(event)
        files = body.get("files") or []
        if not files or len(files) > cfg.max_batch_size:
            return json_response(400, {"error": f"Provide 1..{cfg.max_batch_size} files"})

        uploads: list[dict[str, str]] = []
        now = datetime.now(timezone.utc)
        for idx, fmeta in enumerate(files, start=1):
            filename = Path(str(fmeta.get("filename") or "")).name
            content_type = str(fmeta.get("content_type") or "application/pdf")
            size_bytes = int(fmeta.get("size_bytes") or 0)
            ext = Path(filename).suffix.lower()
            if ext not in SUPPORTED_EXTENSIONS:
                return json_response(400, {"error": f"Unsupported extension: {ext}"})
            if size_bytes > cfg.max_file_size_bytes:
                return json_response(400, {"error": f"File '{filename}' exceeds max size limit"})

            invoice_id = f"{batch_id}-INV-{idx:03d}"
            object_key = f"private/{tenant_id}/{batch_id}/uploads/{invoice_id}_{filename}"
            presigned = store.create_presigned_upload_url(
                object_key, content_type, expires_in=cfg.presigned_url_ttl_seconds
            )
            stub = InvoiceRecord(
                batch_id=batch_id,
                invoice_id=invoice_id,
                source_file_key=object_key,
                source_filename=filename,
                status=InvoiceStatus.UPLOADED,
                extraction_provider="textract",
                created_at=now,
                updated_at=now,
            )
            store.save_invoice(stub)
            uploads.append({"invoice_id": invoice_id, "upload_url": presigned, "object_key": object_key})

        batch.total_files = len(files)
        batch.status = BatchStatus.UPLOADING
        batch.updated_at = now
        store.save_batch(batch)
        return json_response(200, {"batch_id": batch_id, "uploads": uploads})

    # POST /api/v1/batches/{batchId}/complete
    if method == "POST" and path.endswith("/complete"):
        invoices = store.list_invoices(batch_id)
        if not invoices:
            return json_response(400, {"error": "No uploaded invoices found for batch"})

        sfn = sfn_client or boto3.client("stepfunctions", region_name=cfg.aws_region)
        sfn_input = {
            "tenant_id": tenant_id,
            "batch_id": batch_id,
            "invoices": [
                {
                    "tenant_id": tenant_id,
                    "batch_id": batch_id,
                    "invoice_id": inv.invoice_id,
                    "source_file_key": inv.source_file_key,
                    "source_filename": inv.source_filename,
                }
                for inv in invoices
            ],
        }
        exec_resp = sfn.start_execution(
            stateMachineArn=cfg.state_machine_arn,
            name=f"{batch_id}-{uuid.uuid4().hex[:8]}",
            input=json.dumps(sfn_input),
        )
        batch.status = BatchStatus.PROCESSING
        batch.updated_at = datetime.now(timezone.utc)
        store.save_batch(batch)
        return json_response(
            202,
            {
                "batch_id": batch_id,
                "status": batch.status.value,
                "execution_arn": exec_resp.get("executionArn"),
            },
        )

    # GET /api/v1/batches/{batchId}/status
    if method == "GET" and path.endswith("/status"):
        invoices = store.list_invoices(batch_id)
        return json_response(
            200,
            {
                "batch": batch.model_dump(mode="json"),
                "exception_summary": summarize_exceptions(invoices).model_dump(mode="json"),
            },
        )

    # GET /api/v1/batches/{batchId}/invoices
    if method == "GET" and path.endswith("/invoices"):
        invoices = store.list_invoices(batch_id)
        return json_response(200, [inv.model_dump(mode="json") for inv in invoices])

    # GET /api/v1/batches/{batchId}
    if method == "GET":
        invoices = store.list_invoices(batch_id)
        return json_response(
            200,
            {
                "batch": batch.model_dump(mode="json"),
                "exception_summary": summarize_exceptions(invoices).model_dump(mode="json"),
            },
        )

    return json_response(404, {"error": "Route not found"})
