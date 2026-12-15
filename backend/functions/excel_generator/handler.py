"""Lambda handler for Draft & Final Excel generation, export listing, and S3 presigned URLs."""

from __future__ import annotations

import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from functions.common import build_store_from_env, get_tenant_id, json_response
from shared.config import get_settings
from shared.export import generate_excel_workbook
from shared.schemas import BatchStatus, ExportJobRecord

XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def lambda_handler(
    event: dict[str, Any],
    context: Any = None,
    *,
    store: Any | None = None,
) -> dict[str, Any]:
    store = store or build_store_from_env()
    cfg = get_settings()
    tenant_id = get_tenant_id(event)
    req_ctx = event.get("requestContext") or {}
    http = req_ctx.get("http") or {}
    method = (http.get("method") or event.get("httpMethod") or "POST").upper()
    path = http.get("path") or event.get("rawPath") or event.get("path") or ""
    path_params = event.get("pathParameters") or {}

    # GET /api/v1/exports/{exportId}/download
    if method == "GET" and path.endswith("/download"):
        export_id = path_params.get("exportId")
        qs = event.get("queryStringParameters") or {}
        batch_id = qs.get("batch_id")
        if not export_id:
            return json_response(400, {"error": "Missing exportId"})

        job = store.get_export(tenant_id, export_id, batch_id=batch_id)
        if not job:
            if not batch_id or not store.get_batch(tenant_id, batch_id):
                return json_response(404, {"error": "Export job not found"})
            object_key = qs.get("object_key") or f"private/{tenant_id}/{batch_id}/exports/{export_id}.xlsx"
            filename = f"{export_id}.xlsx"
        else:
            object_key = job.file_path
            filename = job.filename

        download_url = store.create_presigned_download_url(
            object_key, expires_in=cfg.presigned_url_ttl_seconds
        )
        return json_response(
            200,
            {"export_id": export_id, "filename": filename, "download_url": download_url},
        )

    batch_id = path_params.get("batchId") or path_params.get("id")
    if not batch_id:
        return json_response(400, {"error": "Missing batchId"})

    batch = store.get_batch(tenant_id, batch_id)
    if not batch:
        return json_response(404, {"error": "Batch not found"})

    # GET /api/v1/batches/{batchId}/exports
    if method == "GET" and path.endswith("/exports"):
        exports = store.list_exports(tenant_id, batch_id)
        return json_response(200, [e.model_dump(mode="json") for e in exports])

    # POST /api/v1/batches/{batchId}/exports or /exports/final
    if method == "POST" and (path.endswith("/exports") or path.endswith("/exports/final")):
        export_type = "FINAL" if path.endswith("/exports/final") else "DRAFT"
        invoices = store.list_invoices(batch_id)
        if not invoices:
            return json_response(400, {"error": "No invoices available in batch"})

        export_id = f"EXP-{uuid.uuid4().hex[:8].upper()}"
        prefix = "Final" if export_type == "FINAL" else "Draft"
        filename = f"InvoiceIQ_{prefix}_{batch_id}.xlsx"
        tmp_path = Path(tempfile.gettempdir()) / f"{export_id}_{filename}"
        generate_excel_workbook(batch, invoices, tmp_path, workbook_type=export_type)

        object_key = f"private/{tenant_id}/{batch_id}/exports/{export_id}.xlsx"
        store.upload_file(tmp_path, object_key, XLSX_CONTENT_TYPE)
        download_url = store.create_presigned_download_url(
            object_key, expires_in=cfg.presigned_url_ttl_seconds
        )

        if export_type == "FINAL":
            batch.status = BatchStatus.COMPLETED
            batch.updated_at = datetime.now(timezone.utc)
            store.save_batch(batch)

        job = ExportJobRecord(
            export_id=export_id,
            batch_id=batch_id,
            export_type=export_type,
            filename=filename,
            file_path=object_key,
        )
        store.save_export(tenant_id, job)
        resp = job.model_dump(mode="json")
        resp["download_url"] = download_url
        return json_response(202, resp)

    return json_response(404, {"error": "Route not found"})
