"""Lambda handler invoked by Step Functions (.waitForTaskToken) to process an invoice.

Executes the ordered OCR fallback chain (`OCR_PROVIDER=auto` -> `textract,bedrock,groq`):
1. Starts async Textract `StartExpenseAnalysis` first when `textract` leads the chain.
2. If Textract fails to start (or if `bedrock`/`groq` lead the chain), silently falls back
   to Amazon Bedrock and then Groq API before failing.
3. Never halts the Step Functions batch on a single failed invoice.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any

import boto3
from domains.schemas import InvoiceRecord, InvoiceStatus
from infra.aws.secrets import get_groq_api_key_from_secret
from infra.aws.step_functions import persist_and_resume_step_functions
from infra.aws.storage import build_store_from_env
from infra.aws.textract import TextractClient
from infra.config import get_settings, resolve_ocr_chain
from infra.ocr import extract_with_fallback


def lambda_handler(
    event: dict[str, Any],
    context: Any = None,
    *,
    store: Any | None = None,
    textract_client: TextractClient | None = None,
    sfn_client: Any | None = None,
    bedrock_client: Any | None = None,
    groq_client: Any | None = None,
) -> dict[str, Any]:
    """Process an invoice using the configured OCR fallback chain."""
    store = store or build_store_from_env()
    cfg = get_settings()

    task_token = event["TaskToken"]
    tenant_id = event["tenant_id"]
    batch_id = event["batch_id"]
    invoice_id = event["invoice_id"]
    source_file_key = event["source_file_key"]
    source_filename = event["source_filename"]

    inv = store.get_invoice(invoice_id, batch_id=batch_id)
    if inv:
        inv.status = InvoiceStatus.PROCESSING
        inv.updated_at = datetime.now(UTC)
        store.save_invoice(inv)

    chain = resolve_ocr_chain(include_local=False)
    sfn = sfn_client or boto3.client("stepfunctions", region_name=cfg.aws_region)
    api_key = get_groq_api_key_from_secret()

    raw_bytes: bytes | None = None
    if hasattr(store, "get_object_bytes"):
        fetched = store.get_object_bytes(source_file_key)
        if isinstance(fetched, (bytes, bytearray)) and len(fetched) > 0:
            raw_bytes = bytes(fetched)

    if chain == ["textract"] and raw_bytes is None:
        record: InvoiceRecord | None = None
        meta: dict[str, Any] = {"defer_async_textract": True, "attempts": []}
    else:
        record, meta = extract_with_fallback(
            batch_id=batch_id,
            invoice_id=invoice_id,
            source_file_key=source_file_key,
            source_filename=source_filename,
            file_bytes=raw_bytes,
            include_local=False,
            defer_async_textract=True,
            region_name=cfg.aws_region,
            groq_api_key=api_key,
            textract_client=textract_client,
            bedrock_client=bedrock_client,
            groq_client=groq_client,
        )

    # Hand off to async Textract if reached in chain
    if record is None and meta.get("defer_async_textract"):
        textract = textract_client or TextractClient(region_name=cfg.aws_region)
        idempotency_token = hashlib.sha256(f"{batch_id}:{invoice_id}".encode()).hexdigest()[:64]
        try:
            job_id = textract.start_expense_analysis_s3(
                bucket=store.documents_bucket,
                object_key=source_file_key,
                sns_topic_arn=cfg.textract_sns_topic_arn or None,
                role_arn=cfg.textract_sns_role_arn or None,
                client_request_token=idempotency_token,
            )
            store.put_textract_job(
                textract_job_id=job_id,
                tenant_id=tenant_id,
                batch_id=batch_id,
                invoice_id=invoice_id,
                source_file_key=source_file_key,
                source_filename=source_filename,
                task_token=task_token,
            )
            return {
                "textract_job_id": job_id,
                "invoice_id": invoice_id,
                "attempts": meta.get("attempts", []),
            }
        except Exception as textract_exc:
            # Silent fallback from Textract to remaining providers in chain (bedrock -> groq)
            attempts = list(meta.get("attempts", []))
            attempts.append(f"textract: {textract_exc}")
            tx_idx = chain.index("textract")
            remaining = [p for p in chain[tx_idx + 1 :] if p != "textract"]
            if remaining:
                record, fb_meta = extract_with_fallback(
                    batch_id=batch_id,
                    invoice_id=invoice_id,
                    source_file_key=source_file_key,
                    source_filename=source_filename,
                    file_bytes=raw_bytes,
                    provider=",".join(remaining),
                    include_local=False,
                    defer_async_textract=False,
                    region_name=cfg.aws_region,
                    groq_api_key=api_key,
                    bedrock_client=bedrock_client,
                    groq_client=groq_client,
                )
                meta = {
                    **fb_meta,
                    "attempts": attempts + list(fb_meta.get("attempts", [])),
                }
            else:
                now = datetime.now(UTC)
                record = InvoiceRecord(
                    batch_id=batch_id,
                    invoice_id=invoice_id,
                    source_file_key=source_file_key,
                    source_filename=source_filename,
                    status=InvoiceStatus.FAILED,
                    failure_reason=f"All OCR providers failed: [{'; '.join(attempts)}]",
                    extraction_provider="textract",
                    created_at=now,
                    updated_at=now,
                )
                meta = {"provider": "failed", "attempts": attempts}

    assert record is not None
    saved = persist_and_resume_step_functions(
        record=record,
        raw_archive=meta.get("raw_archive"),
        store=store,
        sfn=sfn,
        task_token=task_token,
        tenant_id=tenant_id,
        batch_id=batch_id,
        invoice_id=invoice_id,
    )
    return {
        "invoice_id": invoice_id,
        "status": saved.status.value,
        "provider": saved.extraction_provider,
        "attempts": meta.get("attempts", []),
    }
