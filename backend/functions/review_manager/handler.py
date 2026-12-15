"""Lambda handler for Human Review corrections, approvals, rejections, and batch completion."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from functions.common import (
    build_store_from_env,
    get_tenant_id,
    json_response,
    parse_json_body,
)
from shared.review import (
    InvalidCorrectionFieldError,
    VersionConflictError,
    apply_invoice_corrections,
    approve_invoice,
    complete_batch_review,
    reject_invoice,
)
from shared.schemas import BatchStatus, InvoiceStatus


def lambda_handler(
    event: dict[str, Any],
    context: Any = None,
    *,
    store: Any | None = None,
) -> dict[str, Any]:
    store = store or build_store_from_env()
    tenant_id = get_tenant_id(event)
    req_ctx = event.get("requestContext") or {}
    http = req_ctx.get("http") or {}
    method = (http.get("method") or event.get("httpMethod") or "POST").upper()
    path = http.get("path") or event.get("rawPath") or event.get("path") or ""
    path_params = event.get("pathParameters") or {}
    body = parse_json_body(event)

    # POST /api/v1/batches/{batchId}/review/complete
    if method == "POST" and path.endswith("/review/complete"):
        batch_id = path_params.get("batchId")
        if not batch_id:
            return json_response(400, {"error": "Missing batchId"})
        batch = store.get_batch(tenant_id, batch_id)
        if not batch:
            return json_response(404, {"error": "Batch not found"})

        invoices = store.list_invoices(batch_id)
        updated_batch = complete_batch_review(batch, invoices)
        for inv in invoices:
            store.save_invoice(inv)
        store.save_batch(updated_batch)
        return json_response(200, updated_batch.model_dump(mode="json"))

    invoice_id = path_params.get("invoiceId")
    if not invoice_id:
        return json_response(400, {"error": "Missing invoiceId"})

    inv = store.get_invoice(invoice_id)
    if not inv:
        return json_response(404, {"error": "Invoice not found"})

    batch = store.get_batch(tenant_id, inv.batch_id)
    if not batch:
        return json_response(404, {"error": "Invoice not found"})

    # PATCH /api/v1/invoices/{invoiceId}
    if method == "PATCH":
        expected_version = int(body.get("version") or 0)
        updates = body.get("updates") or {}
        if expected_version < 1 or not isinstance(updates, dict):
            return json_response(400, {"error": "version (>=1) and updates dict required"})

        all_invoices = store.list_invoices(inv.batch_id)
        try:
            updated = apply_invoice_corrections(
                inv,
                updates,
                expected_version=expected_version,
                corrected_by=str(body.get("corrected_by") or tenant_id),
                reason=body.get("reason"),
                batch_invoices=all_invoices,
            )
            store.save_invoice(updated, expected_version=expected_version)
        except VersionConflictError as exc:
            return json_response(409, {"error": str(exc)})
        except (InvalidCorrectionFieldError, ValueError) as exc:
            return json_response(400, {"error": str(exc)})

        batch.status = BatchStatus.REVIEW_IN_PROGRESS
        batch.review_required = sum(
            1 for i in store.list_invoices(inv.batch_id) if i.status == InvoiceStatus.REVIEW_REQUIRED
        )
        batch.updated_at = datetime.now(timezone.utc)
        store.save_batch(batch)
        return json_response(200, updated.model_dump(mode="json"))

    # POST /api/v1/invoices/{invoiceId}/approve
    if method == "POST" and path.endswith("/approve"):
        expected_version = body.get("version")
        try:
            updated = approve_invoice(inv, expected_version=expected_version)
            store.save_invoice(updated, expected_version=expected_version)
        except VersionConflictError as exc:
            return json_response(409, {"error": str(exc)})
        except ValueError as exc:
            return json_response(400, {"error": str(exc)})
        return json_response(200, updated.model_dump(mode="json"))

    # POST /api/v1/invoices/{invoiceId}/reject
    if method == "POST" and path.endswith("/reject"):
        expected_version = body.get("version")
        reason = str(body.get("reason") or "Flagged for correction")
        try:
            updated = reject_invoice(inv, reason=reason, expected_version=expected_version)
            store.save_invoice(updated, expected_version=expected_version)
        except VersionConflictError as exc:
            return json_response(409, {"error": str(exc)})
        return json_response(200, updated.model_dump(mode="json"))

    return json_response(404, {"error": "Route not found"})
