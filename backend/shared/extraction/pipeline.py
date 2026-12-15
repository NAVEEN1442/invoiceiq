"""AWS-independent batch processing pipeline for extracting and validating invoices."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from shared.calculations import detect_duplicates, validate_invoice
from shared.config import get_settings, resolve_ocr_chain
from shared.enrichment import enrich_invoice_with_groq
from shared.extraction.fallback import extract_with_fallback
from shared.extraction.textract_client import TextractClient
from shared.schemas import BatchRecord, BatchStatus, InvoiceRecord, InvoiceStatus

SUPPORTED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}
MAX_BATCH_SIZE = 50


def process_invoice_file(
    file_path: Path,
    *,
    batch_id: str,
    invoice_id: str,
    provider: str | None = None,
    region: str = "us-east-1",
    textract_client: TextractClient | None = None,
    enable_ai: bool = False,
) -> InvoiceRecord:
    """Extract and validate a single invoice file using the configured OCR fallback chain."""
    try:
        if not file_path.exists():
            raise FileNotFoundError(f"Invoice file not found: {file_path}")

        record, _ = extract_with_fallback(
            batch_id=batch_id,
            invoice_id=invoice_id,
            source_file_key=str(file_path),
            source_filename=file_path.name,
            file_path=file_path,
            provider=provider,
            include_local=True,
            defer_async_textract=False,
            region_name=region,
            textract_client=textract_client,
        )
        assert record is not None

        if record.status == InvoiceStatus.FAILED:
            return record

        validated = validate_invoice(record)
        if enable_ai:
            validated = enrich_invoice_with_groq(validated)
        return validated
    except Exception as exc:
        now = datetime.now(timezone.utc)
        return InvoiceRecord(
            batch_id=batch_id,
            invoice_id=invoice_id,
            source_file_key=str(file_path),
            source_filename=file_path.name,
            status=InvoiceStatus.FAILED,
            failure_reason=str(exc),
            extraction_provider=provider or get_settings().ocr_provider,
            created_at=now,
            updated_at=now,
        )


def process_batch_directory(
    input_dir: Path,
    *,
    batch_id: str,
    batch_name: str = "Local GST Invoice Batch",
    provider: str | None = None,
    region: str = "us-east-1",
    enable_ai: bool = False,
) -> tuple[BatchRecord, list[InvoiceRecord]]:
    """Process up to 50 invoice files in a directory and return BatchRecord + InvoiceRecords."""
    files = sorted(
        p for p in input_dir.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    )
    if len(files) > MAX_BATCH_SIZE:
        raise ValueError(f"Batch capacity exceeded: {len(files)} files found, max is {MAX_BATCH_SIZE}")

    chain = resolve_ocr_chain(provider, include_local=True)
    client = TextractClient(region_name=region) if chain == ["textract"] else None
    invoices: list[InvoiceRecord] = []

    for idx, file_path in enumerate(files, start=1):
        invoice_id = f"INV-{idx:03d}"
        record = process_invoice_file(
            file_path,
            batch_id=batch_id,
            invoice_id=invoice_id,
            provider=provider,
            region=region,
            textract_client=client,
            enable_ai=enable_ai,
        )
        invoices.append(record)

    detect_duplicates(invoices)

    completed = sum(1 for inv in invoices if inv.status != InvoiceStatus.FAILED)
    failed = sum(1 for inv in invoices if inv.status == InvoiceStatus.FAILED)
    review_req = sum(1 for inv in invoices if inv.status == InvoiceStatus.REVIEW_REQUIRED)

    if failed > 0 and completed > 0:
        batch_status = BatchStatus.PARTIALLY_FAILED
    elif failed == len(invoices) and len(invoices) > 0:
        batch_status = BatchStatus.PARTIALLY_FAILED
    else:
        batch_status = BatchStatus.REVIEW_PENDING

    now = datetime.now(timezone.utc)
    batch = BatchRecord(
        batch_id=batch_id,
        batch_name=batch_name,
        total_files=len(files),
        completed_files=completed,
        failed_files=failed,
        review_required=review_req,
        status=batch_status,
        created_at=now,
        updated_at=now,
    )
    return batch, invoices
