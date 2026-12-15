"""Deterministic GST validation, arithmetic verification, and duplicate detection."""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
import re

from shared.gst import GST_STATE_CODES, resolve_state_code, validate_gstin
from shared.schemas import (
    ExceptionSummary,
    FindingSeverity,
    InvoiceRecord,
    InvoiceStatus,
    TaxRegime,
    ValidationFinding,
    ValidationStatus,
)

CONFIDENCE_THRESHOLD = 0.85
AMOUNT_TOLERANCE = Decimal("0.50")
LINE_ITEM_TOLERANCE = Decimal("0.20")
ROUND_OFF_WARNING_THRESHOLD = Decimal("1.00")
HSN_SAC_REGEX = re.compile(r"^\d{4}(\d{2})?(\d{2})?$")


def validate_invoice(invoice: InvoiceRecord) -> InvoiceRecord:
    """Run all deterministic GST, arithmetic, completeness, and confidence checks on an invoice.

    Mutates and returns the updated InvoiceRecord with `validation_errors`, `validation_status`,
    `uncertain_fields`, `tax_regime`, and `status`.
    """
    findings: list[ValidationFinding] = []
    uncertain: list[str] = []

    # 1. Missing mandatory header fields
    required_checks = [
        ("invoice_number", invoice.invoice_number, "MISSING_INVOICE_NUMBER", "Invoice number is missing"),
        ("invoice_date", invoice.invoice_date, "MISSING_INVOICE_DATE", "Invoice date is missing"),
        ("vendor.name", invoice.vendor.name, "MISSING_VENDOR_NAME", "Vendor name is missing"),
        ("vendor.gstin", invoice.vendor.gstin or invoice.vendor.gstin_raw, "MISSING_VENDOR_GSTIN", "Vendor GSTIN is missing"),
    ]
    for field_name, val, code, msg in required_checks:
        if val is None or (isinstance(val, str) and not val.strip()):
            findings.append(
                ValidationFinding(
                    code=code,
                    severity=FindingSeverity.ERROR,
                    field=field_name,
                    message=msg,
                )
            )
            if field_name not in uncertain:
                uncertain.append(field_name)

    if invoice.tax.grand_total <= Decimal("0.00"):
        findings.append(
            ValidationFinding(
                code="INVALID_GRAND_TOTAL",
                severity=FindingSeverity.ERROR,
                field="tax.grand_total",
                message="Grand total is zero or negative",
                actual_value=str(invoice.tax.grand_total),
            )
        )

    if invoice.invoice_date and invoice.due_date and invoice.due_date < invoice.invoice_date:
        findings.append(
            ValidationFinding(
                code="DUE_DATE_BEFORE_INVOICE_DATE",
                severity=FindingSeverity.WARNING,
                field="due_date",
                message="Due date is earlier than invoice date",
                expected_value=f">= {invoice.invoice_date.isoformat()}",
                actual_value=invoice.due_date.isoformat(),
            )
        )

    if abs(invoice.tax.round_off) > ROUND_OFF_WARNING_THRESHOLD:
        findings.append(
            ValidationFinding(
                code="EXCESSIVE_ROUND_OFF",
                severity=FindingSeverity.WARNING,
                field="tax.round_off",
                message=f"Round-off amount ({invoice.tax.round_off}) exceeds ₹{ROUND_OFF_WARNING_THRESHOLD}",
                actual_value=str(invoice.tax.round_off),
            )
        )

    # 2. Vendor GSTIN validation (preserve raw value even if invalid)
    vendor_gstin_input = invoice.vendor.gstin or invoice.vendor.gstin_raw
    if vendor_gstin_input:
        v_res = validate_gstin(vendor_gstin_input)
        invoice.vendor.gstin_raw = invoice.vendor.gstin_raw or vendor_gstin_input
        invoice.vendor.gstin = v_res.normalized
        invoice.vendor.gstin_valid = v_res.is_valid
        invoice.vendor.state_code = v_res.state_code
        invoice.vendor.state_name = v_res.state_name
        invoice.vendor.pan = v_res.pan
        if not v_res.is_valid:
            for err in v_res.errors:
                findings.append(
                    ValidationFinding(
                        code="INVALID_VENDOR_GSTIN",
                        severity=FindingSeverity.ERROR,
                        field="vendor.gstin",
                        message=f"Vendor GSTIN validation failed (format/checksum check only): {err}",
                        actual_value=v_res.normalized,
                    )
                )
            if "vendor.gstin" not in uncertain:
                uncertain.append("vendor.gstin")

    # 3. Buyer GSTIN validation (B2B expects buyer GSTIN; missing is WARNING for B2C/unregistered review)
    buyer_gstin_input = invoice.buyer.gstin or invoice.buyer.gstin_raw
    if buyer_gstin_input:
        b_res = validate_gstin(buyer_gstin_input)
        invoice.buyer.gstin_raw = invoice.buyer.gstin_raw or buyer_gstin_input
        invoice.buyer.gstin = b_res.normalized
        invoice.buyer.gstin_valid = b_res.is_valid
        invoice.buyer.state_code = b_res.state_code
        invoice.buyer.state_name = b_res.state_name
        invoice.buyer.pan = b_res.pan
        if not b_res.is_valid:
            for err in b_res.errors:
                findings.append(
                    ValidationFinding(
                        code="INVALID_BUYER_GSTIN",
                        severity=FindingSeverity.ERROR,
                        field="buyer.gstin",
                        message=f"Buyer GSTIN validation failed (format/checksum check only): {err}",
                        actual_value=b_res.normalized,
                    )
                )
            if "buyer.gstin" not in uncertain:
                uncertain.append("buyer.gstin")
    else:
        findings.append(
            ValidationFinding(
                code="MISSING_BUYER_GSTIN",
                severity=FindingSeverity.WARNING,
                field="buyer.gstin",
                message="Buyer GSTIN is missing; verify whether invoice is B2C or unregistered recipient",
            )
        )
        if "buyer.gstin" not in uncertain:
            uncertain.append("buyer.gstin")

    # 4. Determine Place of Supply & Tax Regime consistency (CGST+SGST vs IGST)
    pos_code = invoice.place_of_supply_code or resolve_state_code(invoice.place_of_supply)
    if not pos_code and invoice.buyer.state_code:
        pos_code = invoice.buyer.state_code
    if pos_code:
        invoice.place_of_supply_code = pos_code
        if not invoice.place_of_supply and pos_code in GST_STATE_CODES:
            invoice.place_of_supply = f"{pos_code} - {GST_STATE_CODES[pos_code]}"

    if invoice.vendor.state_code and pos_code:
        if invoice.vendor.state_code == pos_code:
            invoice.tax_regime = TaxRegime.INTRA_STATE
        else:
            invoice.tax_regime = TaxRegime.INTER_STATE
    elif invoice.tax.igst > 0 and invoice.tax.cgst == 0 and invoice.tax.sgst == 0:
        invoice.tax_regime = TaxRegime.INTER_STATE
    elif (invoice.tax.cgst > 0 or invoice.tax.sgst > 0) and invoice.tax.igst == 0:
        invoice.tax_regime = TaxRegime.INTRA_STATE

    if invoice.tax_regime == TaxRegime.INTRA_STATE:
        if invoice.tax.igst > Decimal("0.00"):
            findings.append(
                ValidationFinding(
                    code="TAX_TYPE_MISMATCH",
                    severity=FindingSeverity.ERROR,
                    field="tax.igst",
                    message="Intra-state supply should charge CGST + SGST, not IGST",
                    expected_value="0.00",
                    actual_value=str(invoice.tax.igst),
                )
            )
        if abs(invoice.tax.cgst - invoice.tax.sgst) > LINE_ITEM_TOLERANCE:
            findings.append(
                ValidationFinding(
                    code="CGST_SGST_ASYMMETRY",
                    severity=FindingSeverity.ERROR,
                    field="tax.cgst",
                    message="CGST and SGST must be equal for intra-state supply",
                    expected_value=str(invoice.tax.cgst),
                    actual_value=str(invoice.tax.sgst),
                )
            )
    elif invoice.tax_regime == TaxRegime.INTER_STATE:
        if invoice.tax.cgst > Decimal("0.00") or invoice.tax.sgst > Decimal("0.00"):
            findings.append(
                ValidationFinding(
                    code="TAX_TYPE_MISMATCH",
                    severity=FindingSeverity.ERROR,
                    field="tax.cgst",
                    message="Inter-state supply should charge IGST, not CGST/SGST",
                    expected_value="0.00",
                    actual_value=f"CGST={invoice.tax.cgst}, SGST={invoice.tax.sgst}",
                )
            )

    # 5. Line-item level arithmetic checks
    if not invoice.line_items:
        findings.append(
            ValidationFinding(
                code="NO_LINE_ITEMS",
                severity=FindingSeverity.WARNING,
                field="line_items",
                message="No line items extracted from invoice",
            )
        )
    else:
        sum_taxable = Decimal("0.00")
        sum_cgst = Decimal("0.00")
        sum_sgst = Decimal("0.00")
        sum_igst = Decimal("0.00")
        sum_cess = Decimal("0.00")

        for item in invoice.line_items:
            expected_line_taxable = (item.quantity * item.unit_price) - item.discount
            if item.unit_price > 0 and abs(expected_line_taxable - item.taxable_value) > LINE_ITEM_TOLERANCE:
                findings.append(
                    ValidationFinding(
                        code="LINE_TAXABLE_MISMATCH",
                        severity=FindingSeverity.WARNING,
                        field=f"line_items.{item.line_item_id}.taxable_value",
                        message=f"Line item '{item.description}' taxable value differs from qty * unit_price - discount",
                        expected_value=f"{expected_line_taxable:.2f}",
                        actual_value=str(item.taxable_value),
                        page_number=item.page_number,
                    )
                )

            expected_line_total = item.taxable_value + item.cgst + item.sgst + item.igst + item.cess
            if item.total > 0 and abs(expected_line_total - item.total) > LINE_ITEM_TOLERANCE:
                findings.append(
                    ValidationFinding(
                        code="LINE_TOTAL_MISMATCH",
                        severity=FindingSeverity.ERROR,
                        field=f"line_items.{item.line_item_id}.total",
                        message=f"Line item '{item.description}' total differs from taxable + taxes",
                        expected_value=f"{expected_line_total:.2f}",
                        actual_value=str(item.total),
                        page_number=item.page_number,
                    )
                )

            if item.gst_rate is not None and item.taxable_value > 0:
                expected_line_gst = (item.taxable_value * item.gst_rate / Decimal("100"))
                actual_line_gst = item.cgst + item.sgst + item.igst
                if abs(expected_line_gst - actual_line_gst) > AMOUNT_TOLERANCE:
                    findings.append(
                        ValidationFinding(
                            code="LINE_GST_RATE_MISMATCH",
                            severity=FindingSeverity.WARNING,
                            field=f"line_items.{item.line_item_id}",
                            message=f"Line item '{item.description}' GST ({actual_line_gst}) does not match rate {item.gst_rate}%",
                            expected_value=f"{expected_line_gst:.2f}",
                            actual_value=f"{actual_line_gst:.2f}",
                            page_number=item.page_number,
                        )
                    )

            if item.hsn_sac:
                cleaned_hsn = item.hsn_sac.strip()
                if not HSN_SAC_REGEX.match(cleaned_hsn):
                    findings.append(
                        ValidationFinding(
                            code="INVALID_HSN_SAC",
                            severity=FindingSeverity.WARNING,
                            field=f"line_items.{item.line_item_id}.hsn_sac",
                            message=f"HSN/SAC '{cleaned_hsn}' should be 4, 6, or 8 digits",
                            actual_value=cleaned_hsn,
                            page_number=item.page_number,
                        )
                    )
            else:
                findings.append(
                    ValidationFinding(
                        code="MISSING_HSN_SAC",
                        severity=FindingSeverity.INFO,
                        field=f"line_items.{item.line_item_id}.hsn_sac",
                        message=f"Line item '{item.description}' is missing an HSN/SAC code",
                        page_number=item.page_number,
                    )
                )

            for li_field, li_score in item.confidence.items():
                if li_score < CONFIDENCE_THRESHOLD:
                    full_li_field = f"line_items.{item.line_item_id}.{li_field}"
                    if full_li_field not in uncertain:
                        uncertain.append(full_li_field)
                    findings.append(
                        ValidationFinding(
                            code="LOW_CONFIDENCE_LINE_ITEM",
                            severity=FindingSeverity.WARNING,
                            field=full_li_field,
                            message=f"Line item '{item.description}' field '{li_field}' confidence ({li_score:.0%}) is below threshold ({CONFIDENCE_THRESHOLD:.0%})",
                            actual_value=f"{li_score:.2f}",
                            page_number=item.page_number,
                        )
                    )

            sum_taxable += item.taxable_value
            sum_cgst += item.cgst
            sum_sgst += item.sgst
            sum_igst += item.igst
            sum_cess += item.cess

        if abs(sum_taxable - invoice.tax.taxable_value) > AMOUNT_TOLERANCE:
            findings.append(
                ValidationFinding(
                    code="HEADER_LINE_TAXABLE_MISMATCH",
                    severity=FindingSeverity.ERROR,
                    field="tax.taxable_value",
                    message="Sum of line-item taxable values does not match header taxable value",
                    expected_value=f"{sum_taxable:.2f}",
                    actual_value=str(invoice.tax.taxable_value),
                )
            )
        if abs((sum_cgst + sum_sgst + sum_igst + sum_cess) - (invoice.tax.cgst + invoice.tax.sgst + invoice.tax.igst + invoice.tax.cess)) > AMOUNT_TOLERANCE:
            findings.append(
                ValidationFinding(
                    code="HEADER_LINE_TAX_MISMATCH",
                    severity=FindingSeverity.ERROR,
                    field="tax",
                    message="Sum of line-item taxes does not match header tax totals",
                    expected_value=f"{(sum_cgst + sum_sgst + sum_igst + sum_cess):.2f}",
                    actual_value=f"{(invoice.tax.cgst + invoice.tax.sgst + invoice.tax.igst + invoice.tax.cess):.2f}",
                )
            )

    # 6. Grand total verification:
    # Expected Total = Taxable Value + CGST + SGST + IGST + Cess + Other Charges + Round Off
    expected_grand_total = (
        invoice.tax.taxable_value
        + invoice.tax.cgst
        + invoice.tax.sgst
        + invoice.tax.igst
        + invoice.tax.cess
        + invoice.tax.other_charges
        + invoice.tax.round_off
    )
    if abs(expected_grand_total - invoice.tax.grand_total) > AMOUNT_TOLERANCE:
        findings.append(
            ValidationFinding(
                code="GRAND_TOTAL_MISMATCH",
                severity=FindingSeverity.ERROR,
                field="tax.grand_total",
                message="Grand total does not equal Taxable Value + CGST + SGST + IGST + Cess + Other Charges + Round Off",
                expected_value=f"{expected_grand_total:.2f}",
                actual_value=str(invoice.tax.grand_total),
            )
        )

    # 7. Multi-page uncertainty check
    for assoc in invoice.page_associations:
        if assoc.uncertain:
            findings.append(
                ValidationFinding(
                    code="UNCERTAIN_PAGE_ASSOCIATION",
                    severity=FindingSeverity.WARNING,
                    field="source_pages",
                    message=assoc.reason or f"Page {assoc.page_number} continuation association is uncertain",
                    page_number=assoc.page_number,
                )
            )

    # 8. Low-confidence extraction check (skip fields already manually verified/corrected)
    for field_name, score in invoice.confidence.items():
        if field_name in invoice.corrections:
            continue
        if score < CONFIDENCE_THRESHOLD:
            if field_name not in uncertain:
                uncertain.append(field_name)
            findings.append(
                ValidationFinding(
                    code="LOW_CONFIDENCE_FIELD",
                    severity=FindingSeverity.WARNING,
                    field=field_name,
                    message=f"Extraction confidence ({score:.0%}) is below review threshold ({CONFIDENCE_THRESHOLD:.0%})",
                    actual_value=f"{score:.2f}",
                )
            )

    invoice.uncertain_fields = uncertain
    invoice.validation_errors = findings

    has_error = any(f.severity == FindingSeverity.ERROR for f in findings)
    has_warning = any(f.severity == FindingSeverity.WARNING for f in findings)

    if has_error:
        invoice.validation_status = ValidationStatus.FAILED
        invoice.status = InvoiceStatus.REVIEW_REQUIRED
    elif has_warning or uncertain:
        invoice.validation_status = ValidationStatus.WARNINGS
        invoice.status = InvoiceStatus.REVIEW_REQUIRED
    else:
        invoice.validation_status = ValidationStatus.PASSED
        invoice.status = InvoiceStatus.READY_FOR_REVIEW

    return invoice


def detect_duplicates(invoices: list[InvoiceRecord]) -> list[InvoiceRecord]:
    """Flag duplicate invoices within a batch by normalized (vendor_gstin, invoice_number)."""
    seen: dict[tuple[str, str], str] = {}
    for inv in invoices:
        if inv.status == InvoiceStatus.FAILED:
            continue
        gstin = (inv.vendor.gstin or "").strip().upper()
        inv_no = (inv.invoice_number or "").strip().upper()
        if not gstin or not inv_no:
            continue
        key = (gstin, inv_no)
        if key in seen:
            inv.is_duplicate = True
            inv.validation_errors.append(
                ValidationFinding(
                    code="DUPLICATE_INVOICE",
                    severity=FindingSeverity.ERROR,
                    field="invoice_number",
                    message=f"Duplicate invoice '{inv.invoice_number}' for vendor GSTIN '{gstin}' (already seen in {seen[key]})",
                    actual_value=inv.invoice_number,
                )
            )
            inv.validation_status = ValidationStatus.FAILED
            inv.status = InvoiceStatus.REVIEW_REQUIRED
        else:
            seen[key] = inv.invoice_id
    return invoices


def summarize_exceptions(invoices: list[InvoiceRecord]) -> ExceptionSummary:
    """Aggregate validation findings across a batch by severity and error code."""
    by_code: Counter[str] = Counter()
    errors = 0
    warnings = 0
    infos = 0
    review_req = 0

    for inv in invoices:
        if inv.status in (InvoiceStatus.REVIEW_REQUIRED, InvoiceStatus.FAILED):
            review_req += 1
        if inv.status == InvoiceStatus.FAILED:
            errors += 1
            by_code["EXTRACTION_FAILED"] += 1
        for f in inv.validation_errors:
            by_code[f.code] += 1
            if f.severity == FindingSeverity.ERROR:
                errors += 1
            elif f.severity == FindingSeverity.WARNING:
                warnings += 1
            else:
                infos += 1

    return ExceptionSummary(
        total_findings=errors + warnings + infos,
        error_count=errors,
        warning_count=warnings,
        info_count=infos,
        invoices_requiring_review=review_req,
        by_code=dict(by_code),
    )
