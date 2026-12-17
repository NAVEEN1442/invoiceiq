"""Step Functions task callback and invoice persistence workflow helper."""

from __future__ import annotations

import json
from typing import Any

from domains.calculations import validate_invoice
from domains.enrichment import enrich_invoice_with_groq
from domains.schemas import InvoiceRecord, InvoiceStatus

from infra.aws.secrets import get_groq_api_key_from_secret
from infra.config import get_settings


def persist_and_resume_step_functions(
    *,
    record: InvoiceRecord,
    raw_archive: dict[str, Any] | None,
    store: Any,
    sfn: Any,
    task_token: str,
    tenant_id: str,
    batch_id: str,
    invoice_id: str,
) -> InvoiceRecord:
    """Archive raw extraction, validate, optionally enrich, save to DynamoDB, and resume SFN."""
    cfg = get_settings()
    if record.status != InvoiceStatus.FAILED:
        if raw_archive:
            raw_s3_key = f"private/{tenant_id}/{batch_id}/raw-extraction/{invoice_id}.json"
            store.put_json_object(raw_s3_key, raw_archive)
        record = validate_invoice(record)
        if cfg.enable_ai:
            api_key = get_groq_api_key_from_secret()
            record = enrich_invoice_with_groq(record, api_key=api_key)

    store.save_invoice(record)
    store.increment_batch_counters(
        tenant_id,
        batch_id,
        completed_delta=1 if record.status != InvoiceStatus.FAILED else 0,
        failed_delta=1 if record.status == InvoiceStatus.FAILED else 0,
        review_required_delta=1 if record.status == InvoiceStatus.REVIEW_REQUIRED else 0,
    )
    sfn.send_task_success(
        taskToken=task_token,
        output=json.dumps({"invoice_id": invoice_id, "status": record.status.value}),
    )
    return record
