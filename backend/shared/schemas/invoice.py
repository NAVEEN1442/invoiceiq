"""Pydantic v2 schemas for Indian GST invoices, line items, validation findings, and batches."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, PlainSerializer

from shared.schemas.enums import (
    BatchStatus,
    FindingSeverity,
    InvoiceStatus,
    ReviewStatus,
    TaxRegime,
    ValidationStatus,
)

TWO_PLACES = Decimal("0.01")


def _parse_decimal(value: Any) -> Decimal:
    """Safely parse numeric/string inputs into Decimal without float imprecision."""
    if value is None or value == "":
        return Decimal("0.00")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    if isinstance(value, str):
        cleaned = (
            value.strip()
            .replace(",", "")
            .replace("₹", "")
            .replace("INR", "")
            .replace("Rs.", "")
            .replace("Rs", "")
            .strip()
        )
        if not cleaned:
            return Decimal("0.00")
        try:
            return Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid decimal value: {value!r}") from exc
    raise ValueError(f"Unsupported type for Decimal: {type(value).__name__}")


def _parse_money(value: Any) -> Decimal:
    return _parse_decimal(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _serialize_decimal(value: Decimal) -> str:
    return str(value)


MoneyDecimal = Annotated[
    Decimal,
    BeforeValidator(_parse_money),
    PlainSerializer(_serialize_decimal, return_type=str, when_used="json"),
]

FlexibleDecimal = Annotated[
    Decimal,
    BeforeValidator(_parse_decimal),
    PlainSerializer(_serialize_decimal, return_type=str, when_used="json"),
]


class PartyInfo(BaseModel):
    """Vendor or buyer details extracted from an invoice."""

    model_config = ConfigDict(extra="ignore")

    name: str | None = None
    gstin: str | None = None
    gstin_raw: str | None = None
    gstin_valid: bool | None = None
    state_code: str | None = None
    state_name: str | None = None
    pan: str | None = None
    address: str | None = None


class LineItem(BaseModel):
    """Individual invoice product or service line item."""

    model_config = ConfigDict(extra="ignore")

    line_item_id: str
    page_number: int = 1
    description: str
    normalized_description: str | None = None
    expense_category: str | None = None
    hsn_sac: str | None = None
    quantity: FlexibleDecimal = Decimal("1")
    unit: str | None = None
    unit_price: MoneyDecimal = Decimal("0.00")
    discount: MoneyDecimal = Decimal("0.00")
    taxable_value: MoneyDecimal = Decimal("0.00")
    gst_rate: FlexibleDecimal | None = None
    cgst: MoneyDecimal = Decimal("0.00")
    sgst: MoneyDecimal = Decimal("0.00")
    igst: MoneyDecimal = Decimal("0.00")
    cess: MoneyDecimal = Decimal("0.00")
    total: MoneyDecimal = Decimal("0.00")
    confidence: dict[str, float] = Field(default_factory=dict)


class TaxBreakdown(BaseModel):
    """Invoice-level GST and financial summary."""

    model_config = ConfigDict(extra="ignore")

    taxable_value: MoneyDecimal = Decimal("0.00")
    cgst: MoneyDecimal = Decimal("0.00")
    sgst: MoneyDecimal = Decimal("0.00")
    igst: MoneyDecimal = Decimal("0.00")
    cess: MoneyDecimal = Decimal("0.00")
    other_charges: MoneyDecimal = Decimal("0.00")
    round_off: MoneyDecimal = Decimal("0.00")
    grand_total: MoneyDecimal = Decimal("0.00")


class ValidationFinding(BaseModel):
    """Deterministic validation or confidence finding requiring attention or audit."""

    model_config = ConfigDict(extra="ignore")

    code: str
    severity: FindingSeverity
    field: str | None = None
    message: str
    expected_value: str | None = None
    actual_value: str | None = None
    page_number: int | None = None


class FieldCorrection(BaseModel):
    """Audit trail entry distinguishing original extracted value from human correction."""

    model_config = ConfigDict(extra="ignore")

    field: str
    extracted_value: str | None = None
    corrected_value: str | None = None
    corrected_by: str | None = None
    corrected_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    reason: str | None = None


class PageAssociation(BaseModel):
    """Tracks multi-page continuation assessment for each page of an uploaded file."""

    model_config = ConfigDict(extra="ignore")

    page_number: int
    invoice_number_seen: str | None = None
    associated: bool = True
    uncertain: bool = False
    reason: str | None = None


class AISuggestion(BaseModel):
    """Optional AI enrichment suggestion for human review (never mutates financial values)."""

    model_config = ConfigDict(extra="ignore")

    field: str
    suggested_value: str
    rationale: str
    confidence: float = 0.0


class ExceptionSummary(BaseModel):
    """Aggregated exception metrics across a batch."""

    model_config = ConfigDict(extra="ignore")

    total_findings: int = 0
    error_count: int = 0
    warning_count: int = 0
    info_count: int = 0
    invoices_requiring_review: int = 0
    by_code: dict[str, int] = Field(default_factory=dict)


class ExportJobRecord(BaseModel):
    """Metadata for a generated Draft or Final Excel export."""

    model_config = ConfigDict(extra="ignore")

    export_id: str
    batch_id: str
    export_type: str  # DRAFT or FINAL
    status: str = "COMPLETED"
    filename: str
    file_path: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class InvoiceRecord(BaseModel):
    """Canonical InvoiceIQ invoice model aligned with DynamoDB and Excel export."""

    model_config = ConfigDict(extra="ignore")

    batch_id: str
    invoice_id: str
    source_file_key: str
    source_filename: str
    page_count: int = 1
    source_pages: list[int] = Field(default_factory=lambda: [1])
    page_associations: list[PageAssociation] = Field(default_factory=list)

    vendor: PartyInfo = Field(default_factory=PartyInfo)
    buyer: PartyInfo = Field(default_factory=PartyInfo)

    invoice_number: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    place_of_supply: str | None = None
    place_of_supply_code: str | None = None
    tax_regime: TaxRegime = TaxRegime.UNKNOWN

    tax: TaxBreakdown = Field(default_factory=TaxBreakdown)
    currency: str = "INR"
    line_items: list[LineItem] = Field(default_factory=list)

    confidence: dict[str, float] = Field(default_factory=dict)
    uncertain_fields: list[str] = Field(default_factory=list)
    validation_errors: list[ValidationFinding] = Field(default_factory=list)
    validation_status: ValidationStatus = ValidationStatus.PASSED
    review_status: ReviewStatus = ReviewStatus.PENDING
    status: InvoiceStatus = InvoiceStatus.EXTRACTED
    corrections: dict[str, FieldCorrection] = Field(default_factory=dict)

    is_duplicate: bool = False
    ai_enriched: bool = False
    ai_suggestions: list[AISuggestion] = Field(default_factory=list)
    extraction_provider: str = "local"
    failure_reason: str | None = None
    version: int = 1
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class BatchRecord(BaseModel):
    """Canonical batch metadata model aligned with invoiceiq-batches table."""

    model_config = ConfigDict(extra="ignore")

    tenant_id: str = "TENANT#LOCAL"
    batch_id: str
    batch_name: str
    total_files: int = 0
    completed_files: int = 0
    failed_files: int = 0
    review_required: int = 0
    status: BatchStatus = BatchStatus.CREATED
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
