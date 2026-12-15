"""Human review service with optimistic locking, audit trails, and re-validation."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from shared.calculations import detect_duplicates, validate_invoice
from shared.schemas import (
    BatchRecord,
    BatchStatus,
    FieldCorrection,
    FindingSeverity,
    InvoiceRecord,
    InvoiceStatus,
    ReviewStatus,
    ValidationFinding,
)
from shared.utils import money, parse_indian_date


class VersionConflictError(Exception):
    """Raised when optimistic locking detects a concurrent modification."""


class InvalidCorrectionFieldError(ValueError):
    """Raised when an unsupported field path is passed to correction API."""


EDITABLE_FIELDS = frozenset(
    {
        "vendor.name",
        "vendor.gstin",
        "buyer.name",
        "buyer.gstin",
        "invoice_number",
        "invoice_date",
        "due_date",
        "place_of_supply",
        "tax.taxable_value",
        "tax.cgst",
        "tax.sgst",
        "tax.igst",
        "tax.cess",
        "tax.other_charges",
        "tax.round_off",
        "tax.grand_total",
    }
)


def _read_field(invoice: InvoiceRecord, field: str) -> str | None:
    if field == "vendor.name":
        return invoice.vendor.name
    if field == "vendor.gstin":
        return invoice.vendor.gstin or invoice.vendor.gstin_raw
    if field == "buyer.name":
        return invoice.buyer.name
    if field == "buyer.gstin":
        return invoice.buyer.gstin or invoice.buyer.gstin_raw
    if field == "invoice_number":
        return invoice.invoice_number
    if field == "invoice_date":
        return invoice.invoice_date.isoformat() if invoice.invoice_date else None
    if field == "due_date":
        return invoice.due_date.isoformat() if invoice.due_date else None
    if field == "place_of_supply":
        return invoice.place_of_supply
    if field.startswith("tax."):
        attr = field.split(".", 1)[1]
        return str(getattr(invoice.tax, attr))
    raise InvalidCorrectionFieldError(f"Field '{field}' is not editable")


def _write_field(invoice: InvoiceRecord, field: str, value: Any) -> str | None:
    if field == "vendor.name":
        invoice.vendor.name = str(value).strip() if value is not None else None
        return invoice.vendor.name
    if field == "vendor.gstin":
        cleaned = str(value).strip().upper() if value is not None else None
        invoice.vendor.gstin = cleaned
        invoice.vendor.gstin_raw = cleaned
        return cleaned
    if field == "buyer.name":
        invoice.buyer.name = str(value).strip() if value is not None else None
        return invoice.buyer.name
    if field == "buyer.gstin":
        cleaned = str(value).strip().upper() if value is not None else None
        invoice.buyer.gstin = cleaned
        invoice.buyer.gstin_raw = cleaned
        return cleaned
    if field == "invoice_number":
        invoice.invoice_number = str(value).strip() if value is not None else None
        return invoice.invoice_number
    if field == "invoice_date":
        parsed = parse_indian_date(str(value)) if value is not None else None
        if value is not None and parsed is None:
            raise ValueError(f"Invalid invoice_date format: {value!r}")
        invoice.invoice_date = parsed
        return parsed.isoformat() if parsed else None
    if field == "due_date":
        parsed = parse_indian_date(str(value)) if value is not None else None
        if value is not None and parsed is None:
            raise ValueError(f"Invalid due_date format: {value!r}")
        invoice.due_date = parsed
        return parsed.isoformat() if parsed else None
    if field == "place_of_supply":
        invoice.place_of_supply = str(value).strip() if value is not None else None
        invoice.place_of_supply_code = None
        return invoice.place_of_supply
    if field.startswith("tax."):
        attr = field.split(".", 1)[1]
        dec_val = money(value)
        setattr(invoice.tax, attr, dec_val)
        return str(dec_val)
    raise InvalidCorrectionFieldError(f"Field '{field}' is not editable")


def apply_invoice_corrections(
    invoice: InvoiceRecord,
    updates: dict[str, Any],
    *,
    expected_version: int,
    corrected_by: str = "accounts_exec",
    reason: str | None = None,
    batch_invoices: list[InvoiceRecord] | None = None,
) -> InvoiceRecord:
    """Apply manual corrections with optimistic locking and re-run validation."""
    if invoice.version != expected_version:
        raise VersionConflictError(
            f"Version conflict for {invoice.invoice_id}: expected {expected_version}, actual {invoice.version}"
        )

    for field in updates:
        if field not in EDITABLE_FIELDS:
            raise InvalidCorrectionFieldError(f"Unsupported correction field: {field}")

    now = datetime.now(timezone.utc)
    for field, new_raw in updates.items():
        prior_val = _read_field(invoice, field)
        new_str = _write_field(invoice, field, new_raw)

        # Preserve original extracted value on repeated edits
        original_extracted = (
            invoice.corrections[field].extracted_value
            if field in invoice.corrections
            else prior_val
        )
        invoice.corrections[field] = FieldCorrection(
            field=field,
            extracted_value=original_extracted,
            corrected_value=new_str,
            corrected_by=corrected_by,
            corrected_at=now,
            reason=reason,
        )

    invoice.review_status = ReviewStatus.IN_REVIEW
    invoice.is_duplicate = False
    validate_invoice(invoice)

    if batch_invoices is not None:
        detect_duplicates(batch_invoices)

    invoice.version += 1
    invoice.updated_at = now
    return invoice


def approve_invoice(
    invoice: InvoiceRecord,
    *,
    expected_version: int | None = None,
) -> InvoiceRecord:
    """Mark an invoice as human-approved."""
    if expected_version is not None and invoice.version != expected_version:
        raise VersionConflictError(
            f"Version conflict for {invoice.invoice_id}: expected {expected_version}, actual {invoice.version}"
        )
    if invoice.status == InvoiceStatus.FAILED:
        raise ValueError("Cannot approve a failed extraction")

    invoice.review_status = ReviewStatus.APPROVED
    invoice.status = InvoiceStatus.APPROVED
    invoice.version += 1
    invoice.updated_at = datetime.now(timezone.utc)
    return invoice


def reject_invoice(
    invoice: InvoiceRecord,
    *,
    reason: str,
    expected_version: int | None = None,
) -> InvoiceRecord:
    """Flag an invoice as rejected / needing further correction."""
    if expected_version is not None and invoice.version != expected_version:
        raise VersionConflictError(
            f"Version conflict for {invoice.invoice_id}: expected {expected_version}, actual {invoice.version}"
        )

    invoice.review_status = ReviewStatus.REJECTED
    invoice.status = InvoiceStatus.REVIEW_REQUIRED
    invoice.validation_errors.append(
        ValidationFinding(
            code="REVIEW_REJECTED",
            severity=FindingSeverity.WARNING,
            message=f"Flagged during review: {reason}",
        )
    )
    invoice.version += 1
    invoice.updated_at = datetime.now(timezone.utc)
    return invoice


def complete_batch_review(batch: BatchRecord, invoices: list[InvoiceRecord]) -> BatchRecord:
    """Transition batch to REVIEW_COMPLETED and refresh review metrics."""
    now = datetime.now(timezone.utc)
    for inv in invoices:
        if inv.review_status == ReviewStatus.APPROVED and inv.status == InvoiceStatus.APPROVED:
            inv.status = InvoiceStatus.FINALIZED
            inv.updated_at = now

    batch.review_required = sum(
        1 for inv in invoices if inv.status in (InvoiceStatus.REVIEW_REQUIRED, InvoiceStatus.FAILED)
    )
    batch.status = BatchStatus.REVIEW_COMPLETED
    batch.updated_at = now
    return batch
