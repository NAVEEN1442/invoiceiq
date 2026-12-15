"""Ordered multi-provider OCR fallback engine (local -> groq -> bedrock -> textract)."""

from __future__ import annotations

import io
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from shared.config import get_settings, resolve_ocr_chain
from shared.extraction.local_extractor import extract_invoice_locally
from shared.extraction.textract_client import TextractClient
from shared.extraction.textract_parser import parse_expense_documents
from shared.extraction.vision_extractor import (
    extract_invoice_with_bedrock,
    extract_invoice_with_groq_vision,
)
from shared.schemas import InvoiceRecord, InvoiceStatus


def extract_with_fallback(
    *,
    batch_id: str,
    invoice_id: str,
    source_file_key: str,
    source_filename: str,
    file_path: Path | None = None,
    file_bytes: bytes | None = None,
    provider: str | None = None,
    include_local: bool = True,
    defer_async_textract: bool = False,
    region_name: str | None = None,
    groq_api_key: str | None = None,
    textract_client: TextractClient | None = None,
    bedrock_client: Any | None = None,
    groq_client: Any | None = None,
) -> tuple[InvoiceRecord | None, dict[str, Any]]:
    """Attempt OCR providers in priority order before failing.

    Returns:
        - `(InvoiceRecord, metadata)` when a provider succeeds or all providers fail
          (`InvoiceRecord.status == InvoiceStatus.FAILED`).
        - `(None, {"defer_async_textract": True, "attempts": [...]})` in AWS Lambda mode
          when earlier sync providers failed/skipped and async Textract should run next.
    """
    cfg = get_settings()
    resolved_region = region_name or cfg.aws_region
    chain = resolve_ocr_chain(provider, include_local=include_local)
    attempts: list[str] = []

    raw_bytes = file_bytes
    if raw_bytes is None and file_path is not None and file_path.exists():
        raw_bytes = file_path.read_bytes()

    # Pre-check PDF readability & page limit before calling any cloud OCR provider
    if source_filename.lower().endswith(".pdf") and raw_bytes is not None:
        try:
            page_count = len(PdfReader(io.BytesIO(raw_bytes)).pages)
            if page_count <= 0:
                raise ValueError("PDF contains zero pages")
            if page_count > cfg.max_pdf_pages:
                raise ValueError(
                    f"PDF page count ({page_count}) exceeds MAX_PDF_PAGES ({cfg.max_pdf_pages})"
                )
        except Exception as exc:
            now = datetime.now(timezone.utc)
            return (
                InvoiceRecord(
                    batch_id=batch_id,
                    invoice_id=invoice_id,
                    source_file_key=source_file_key,
                    source_filename=source_filename,
                    status=InvoiceStatus.FAILED,
                    failure_reason=f"Damaged or oversized PDF: {exc}",
                    extraction_provider="pdf_guard",
                    created_at=now,
                    updated_at=now,
                ),
                {"provider": "failed", "attempts": [f"pdf_guard: {exc}"]},
            )

    for current in chain:
        if current == "local":
            if file_path is None:
                attempts.append("local: skipped (no local file path)")
                continue
            rec = extract_invoice_locally(
                file_path,
                batch_id=batch_id,
                invoice_id=invoice_id,
                source_file_key=source_file_key,
            )
            if rec.status != InvoiceStatus.FAILED:
                return rec, {"provider": "local", "attempts": attempts}
            attempts.append(f"local: {rec.failure_reason}")
            continue

        if current == "groq":
            resolved_key = groq_api_key or cfg.groq_api_key
            if groq_client is None and not resolved_key:
                attempts.append("groq: skipped (GROQ_API_KEY not set)")
                continue
            if not raw_bytes:
                attempts.append("groq: skipped (empty file bytes)")
                continue
            try:
                rec, raw_archive = extract_invoice_with_groq_vision(
                    raw_bytes,
                    batch_id=batch_id,
                    invoice_id=invoice_id,
                    source_file_key=source_file_key,
                    source_filename=source_filename,
                    api_key=resolved_key,
                    client=groq_client,
                )
                return rec, {"provider": "groq", "attempts": attempts, "raw_archive": raw_archive}
            except Exception as exc:
                attempts.append(f"groq: {exc}")
                continue

        if current == "bedrock":
            if not raw_bytes:
                attempts.append("bedrock: skipped (empty file bytes)")
                continue
            try:
                rec, raw_archive = extract_invoice_with_bedrock(
                    raw_bytes,
                    batch_id=batch_id,
                    invoice_id=invoice_id,
                    source_file_key=source_file_key,
                    source_filename=source_filename,
                    region_name=resolved_region,
                    bedrock_client=bedrock_client,
                )
                return rec, {"provider": "bedrock", "attempts": attempts, "raw_archive": raw_archive}
            except Exception as exc:
                attempts.append(f"bedrock: {exc}")
                continue

        if current == "textract":
            if defer_async_textract:
                return None, {"defer_async_textract": True, "attempts": attempts}
            if not raw_bytes:
                attempts.append("textract: skipped (empty file bytes)")
                continue
            try:
                client = textract_client or TextractClient(region_name=resolved_region)
                raw_resp = client.analyze_expense_bytes(raw_bytes)
                rec = parse_expense_documents(
                    raw_resp,
                    batch_id=batch_id,
                    invoice_id=invoice_id,
                    source_file_key=source_file_key,
                    source_filename=source_filename,
                    extraction_provider="textract",
                )
                if rec.status != InvoiceStatus.FAILED:
                    return rec, {"provider": "textract", "attempts": attempts, "raw_archive": raw_resp}
                attempts.append(f"textract: {rec.failure_reason}")
            except Exception as exc:
                attempts.append(f"textract: {exc}")
                continue

    now = datetime.now(timezone.utc)
    summary = "; ".join(attempts) if attempts else "No OCR providers configured"
    return (
        InvoiceRecord(
            batch_id=batch_id,
            invoice_id=invoice_id,
            source_file_key=source_file_key,
            source_filename=source_filename,
            status=InvoiceStatus.FAILED,
            failure_reason=f"All OCR providers failed: [{summary}]",
            extraction_provider=",".join(chain) or "none",
            created_at=now,
            updated_at=now,
        ),
        {"provider": "failed", "attempts": attempts},
    )
