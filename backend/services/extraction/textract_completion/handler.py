"""Lambda handler triggered by SQS on Textract completion notifications.

If async Textract finishes with FAILED or returns empty/unparseable results, silently
falls back through the remaining configured OCR providers (`bedrock -> groq`) before
marking the invoice FAILED.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import boto3
from domains.extraction import parse_expense_documents
from domains.schemas import InvoiceRecord, InvoiceStatus
from infra.aws.secrets import get_groq_api_key_from_secret
from infra.aws.step_functions import persist_and_resume_step_functions
from infra.aws.storage import build_store_from_env
from infra.aws.textract import TextractClient
from infra.config import get_settings, resolve_ocr_chain
from infra.ocr import extract_with_fallback


def _unwrap_sns_sqs_record(record: dict[str, Any]) -> dict[str, Any]:
    body = json.loads(record["body"])
    if isinstance(body, dict) and "Message" in body and isinstance(body["Message"], str):
        return dict(json.loads(body["Message"]))
    return dict(body)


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
    """Process Textract completion notifications with silent Bedrock->Groq fallback."""
    store = store or build_store_from_env()
    cfg = get_settings()
    textract = textract_client or TextractClient(region_name=cfg.aws_region)
    sfn = sfn_client or boto3.client("stepfunctions", region_name=cfg.aws_region)

    chain = resolve_ocr_chain(include_local=False)
    fallback_providers = (
        [p for p in chain[chain.index("textract") + 1 :] if p != "textract"]
        if "textract" in chain
        else []
    )

    processed = 0
    skipped_duplicates = 0

    for sqs_record in event.get("Records") or []:
        msg = _unwrap_sns_sqs_record(sqs_record)
        job_id = str(msg["JobId"])
        job_status = str(msg.get("Status") or "SUCCEEDED").upper()

        job_meta = store.claim_textract_job(job_id, job_status)
        if not job_meta:
            skipped_duplicates += 1
            continue

        task_token = job_meta["task_token"]
        tenant_id = job_meta["tenant_id"]
        batch_id = job_meta["batch_id"]
        invoice_id = job_meta["invoice_id"]
        source_file_key = job_meta["source_file_key"]
        source_filename = job_meta["source_filename"]

        raw_archive: dict[str, Any] | None = None
        record: InvoiceRecord | None = None
        textract_error: str | None = None

        try:
            if job_status != "SUCCEEDED":
                raise RuntimeError(f"Textract job {job_id} ended with status {job_status}")

            raw_result = textract.get_all_expense_analysis(job_id)
            parsed = parse_expense_documents(
                raw_result,
                batch_id=batch_id,
                invoice_id=invoice_id,
                source_file_key=source_file_key,
                source_filename=source_filename,
                extraction_provider="textract",
            )
            if parsed.status == InvoiceStatus.FAILED:
                raise RuntimeError(parsed.failure_reason or "Textract returned empty extraction")
            record = parsed
            raw_archive = raw_result
        except Exception as exc:
            textract_error = str(exc)

        # Silent fallback: Textract failed -> try bedrock -> groq
        if record is None and fallback_providers:
            raw_bytes: bytes | None = None
            if hasattr(store, "get_object_bytes"):
                fetched = store.get_object_bytes(source_file_key)
                if isinstance(fetched, (bytes, bytearray)) and len(fetched) > 0:
                    raw_bytes = bytes(fetched)

            api_key = get_groq_api_key_from_secret()
            fb_record, fb_meta = extract_with_fallback(
                batch_id=batch_id,
                invoice_id=invoice_id,
                source_file_key=source_file_key,
                source_filename=source_filename,
                file_bytes=raw_bytes,
                provider=",".join(fallback_providers),
                include_local=False,
                defer_async_textract=False,
                region_name=cfg.aws_region,
                groq_api_key=api_key,
                bedrock_client=bedrock_client,
                groq_client=groq_client,
            )
            assert fb_record is not None
            if fb_record.status != InvoiceStatus.FAILED:
                record = fb_record
                raw_archive = fb_meta.get("raw_archive")
            else:
                textract_error = f"textract: {textract_error}; {fb_record.failure_reason}"

        if record is None:
            now = datetime.now(UTC)
            record = InvoiceRecord(
                batch_id=batch_id,
                invoice_id=invoice_id,
                source_file_key=source_file_key,
                source_filename=source_filename,
                status=InvoiceStatus.FAILED,
                failure_reason=textract_error or "Extraction failed",
                extraction_provider="textract",
                created_at=now,
                updated_at=now,
            )

        persist_and_resume_step_functions(
            record=record,
            raw_archive=raw_archive,
            store=store,
            sfn=sfn,
            task_token=task_token,
            tenant_id=tenant_id,
            batch_id=batch_id,
            invoice_id=invoice_id,
        )
        processed += 1

    return {"processed": processed, "skipped_duplicates": skipped_duplicates}
