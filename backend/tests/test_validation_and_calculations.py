"""Unit tests for GST arithmetic, tax regime consistency, duplicates, and review flags."""

from datetime import date
from decimal import Decimal

from shared.calculations import detect_duplicates, validate_invoice
from shared.gst import compute_gstin_checksum
from shared.schemas import (
    InvoiceRecord,
    InvoiceStatus,
    LineItem,
    PartyInfo,
    TaxBreakdown,
    ValidationStatus,
)


def _valid_gstin(prefix14: str) -> str:
    return prefix14 + compute_gstin_checksum(prefix14)


def _base_invoice() -> InvoiceRecord:
    return InvoiceRecord(
        batch_id="BATCH-TEST",
        invoice_id="INV-001",
        source_file_key="test.pdf",
        source_filename="test.pdf",
        vendor=PartyInfo(name="Vendor Ltd", gstin=_valid_gstin("29AABCK4321L1Z")),
        buyer=PartyInfo(name="Buyer LLP", gstin=_valid_gstin("29AADCA9981M1Z")),
        invoice_number="INV-100",
        invoice_date=date(2026, 12, 1),
        place_of_supply="29 - Karnataka",
        tax=TaxBreakdown(
            taxable_value=Decimal("10000.00"),
            cgst=Decimal("900.00"),
            sgst=Decimal("900.00"),
            igst=Decimal("0.00"),
            cess=Decimal("0.00"),
            grand_total=Decimal("11800.00"),
        ),
        line_items=[
            LineItem(
                line_item_id="LINE-001",
                description="Software License",
                hsn_sac="998314",
                quantity=Decimal("1"),
                unit_price=Decimal("10000.00"),
                taxable_value=Decimal("10000.00"),
                gst_rate=Decimal("18"),
                cgst=Decimal("900.00"),
                sgst=Decimal("900.00"),
                total=Decimal("11800.00"),
            )
        ],
    )


def test_valid_intra_state_invoice_passes() -> None:
    inv = validate_invoice(_base_invoice())
    assert inv.validation_status == ValidationStatus.PASSED
    assert inv.status == InvoiceStatus.READY_FOR_REVIEW
    assert inv.validation_errors == []


def test_inter_state_using_cgst_sgst_is_flagged() -> None:
    inv = _base_invoice()
    inv.place_of_supply = "33 - Tamil Nadu"
    inv.buyer.gstin = _valid_gstin("33AABCC7712K1Z")
    res = validate_invoice(inv)

    codes = {f.code for f in res.validation_errors}
    assert "TAX_TYPE_MISMATCH" in codes
    assert res.validation_status == ValidationStatus.FAILED
    assert res.status == InvoiceStatus.REVIEW_REQUIRED


def test_grand_total_mismatch_is_flagged() -> None:
    inv = _base_invoice()
    inv.tax.grand_total = Decimal("12000.00")
    res = validate_invoice(inv)

    assert any(f.code == "GRAND_TOTAL_MISMATCH" for f in res.validation_errors)
    assert res.validation_status == ValidationStatus.FAILED


def test_duplicate_detection_in_batch() -> None:
    inv1 = validate_invoice(_base_invoice())
    inv2 = _base_invoice()
    inv2.invoice_id = "INV-002"
    inv2 = validate_invoice(inv2)

    detect_duplicates([inv1, inv2])
    assert inv1.is_duplicate is False
    assert inv2.is_duplicate is True
    assert any(f.code == "DUPLICATE_INVOICE" for f in inv2.validation_errors)
    assert inv2.status == InvoiceStatus.REVIEW_REQUIRED
