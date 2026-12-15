"""Formatted 6-sheet openpyxl Excel workbook generator for InvoiceIQ."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from shared.schemas import (
    BatchRecord,
    FindingSeverity,
    InvoiceRecord,
    InvoiceStatus,
)

CURRENCY_FORMAT = "₹#,##0.00"
DATE_FORMAT = "yyyy-mm-dd"
PERCENT_FORMAT = "0.00\"%\""

HEADER_FILL = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
SUBHEADER_FILL = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
TOTAL_FILL = PatternFill(start_color="F2F4F8", end_color="F2F4F8", fill_type="solid")
TOTAL_FONT = Font(name="Calibri", size=11, bold=True)

UNCERTAIN_FILL = PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")
CORRECTED_FILL = PatternFill(start_color="D9EAD3", end_color="D9EAD3", fill_type="solid")
ERROR_FILL = PatternFill(start_color="F4CCCC", end_color="F4CCCC", fill_type="solid")
WARNING_FILL = PatternFill(start_color="FCE5CD", end_color="FCE5CD", fill_type="solid")
PASSED_FILL = PatternFill(start_color="E2EFDA", end_color="E2EFDA", fill_type="solid")

THIN_BORDER = Border(
    left=Side(style="thin", color="D9D9D9"),
    right=Side(style="thin", color="D9D9D9"),
    top=Side(style="thin", color="D9D9D9"),
    bottom=Side(style="thin", color="D9D9D9"),
)
TOTAL_BORDER = Border(
    top=Side(style="thin", color="1F4E78"),
    bottom=Side(style="double", color="1F4E78"),
    left=Side(style="thin", color="D9D9D9"),
    right=Side(style="thin", color="D9D9D9"),
)


def _style_header_row(ws: Worksheet, row_idx: int, num_cols: int) -> None:
    ws.row_dimensions[row_idx].height = 24
    for col_idx in range(1, num_cols + 1):
        cell = ws.cell(row=row_idx, column=col_idx)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = THIN_BORDER


def _auto_fit_columns(ws: Worksheet, min_width: int = 12, max_width: int = 42) -> None:
    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = 0
        for cell in col:
            val = str(cell.value or "")
            if val.startswith("="):
                val = "₹999,999.99"
            lines = val.splitlines() or [""]
            longest = max(len(line) for line in lines)
            if longest > max_len:
                max_len = longest
        ws.column_dimensions[col_letter].width = max(min_width, min(max_len + 4, max_width))


def _money_float(val: Decimal) -> float:
    return float(val)


def generate_excel_workbook(
    batch: BatchRecord,
    invoices: list[InvoiceRecord],
    output_path: Path,
    *,
    workbook_type: str = "DRAFT",
) -> Path:
    """Generate a formatted 6-sheet InvoiceIQ Excel workbook (Draft or Final)."""
    wb = Workbook()
    # Remove default sheet after creating named sheets
    default_ws = wb.active

    ws_register = wb.create_sheet("Invoice Register")
    ws_items = wb.create_sheet("Invoice Line Items")
    ws_gst = wb.create_sheet("GST Summary")
    ws_vendor = wb.create_sheet("Vendor Summary")
    ws_exceptions = wb.create_sheet("Exceptions")
    ws_meta = wb.create_sheet("Processing Metadata")
    wb.remove(default_ws)

    # Draft includes all non-failed extracted invoices; Final prioritizes approved/reviewed while
    # keeping unresolved exceptions explicitly visible per HLD section 7.
    active_invoices = [inv for inv in invoices if inv.status != InvoiceStatus.FAILED]

    _build_invoice_register(ws_register, active_invoices, workbook_type)
    _build_line_items_sheet(ws_items, active_invoices)
    _build_gst_summary_sheet(ws_gst, len(active_invoices), len(ws_items["A"]) - 2)
    _build_vendor_summary_sheet(ws_vendor, active_invoices)
    _build_exceptions_sheet(ws_exceptions, invoices)
    _build_metadata_sheet(ws_meta, batch, invoices, workbook_type)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    return output_path


def _build_invoice_register(ws: Worksheet, invoices: list[InvoiceRecord], workbook_type: str) -> None:
    headers = [
        "Invoice ID",
        "Source File",
        "Vendor Name",
        "Vendor GSTIN",
        "Buyer Name",
        "Buyer GSTIN",
        "Invoice Number",
        "Invoice Date",
        "Due Date",
        "Place of Supply",
        "Taxable Value",
        "CGST",
        "SGST",
        "IGST",
        "Cess",
        "Other Charges",
        "Round Off",
        "Grand Total",
        "Currency",
        "Validation Status",
        "Review Status",
        "Data Provenance",
    ]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))
    ws.freeze_panes = "A2"

    field_to_col = {
        "vendor.name": 3,
        "vendor.gstin": 4,
        "buyer.name": 5,
        "buyer.gstin": 6,
        "invoice_number": 7,
        "invoice_date": 8,
        "due_date": 9,
        "place_of_supply": 10,
        "tax.taxable_value": 11,
        "tax.cgst": 12,
        "tax.sgst": 13,
        "tax.igst": 14,
        "tax.cess": 15,
        "tax.grand_total": 18,
    }

    for row_idx, inv in enumerate(invoices, start=2):
        provenance = (
            f"Corrected ({len(inv.corrections)} fields)"
            if inv.corrections
            else ("Extracted - Review Required" if inv.uncertain_fields or inv.validation_errors else f"Extracted ({workbook_type})")
        )
        row_values = [
            inv.invoice_id,
            inv.source_filename,
            inv.vendor.name or "",
            inv.vendor.gstin or inv.vendor.gstin_raw or "",
            inv.buyer.name or "",
            inv.buyer.gstin or inv.buyer.gstin_raw or "",
            inv.invoice_number or "",
            inv.invoice_date,
            inv.due_date,
            inv.place_of_supply or "",
            _money_float(inv.tax.taxable_value),
            _money_float(inv.tax.cgst),
            _money_float(inv.tax.sgst),
            _money_float(inv.tax.igst),
            _money_float(inv.tax.cess),
            _money_float(inv.tax.other_charges),
            _money_float(inv.tax.round_off),
            _money_float(inv.tax.grand_total),
            inv.currency,
            inv.validation_status.value,
            inv.review_status.value,
            provenance,
        ]
        ws.append(row_values)

        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.border = THIN_BORDER
            cell.alignment = Alignment(vertical="center")
            if col_idx in (8, 9) and cell.value is not None:
                cell.number_format = DATE_FORMAT
            elif 11 <= col_idx <= 18:
                cell.number_format = CURRENCY_FORMAT
                cell.alignment = Alignment(horizontal="right", vertical="center")

        # Highlight uncertain / unverified fields in amber (never pretend uncertain = verified)
        for u_field in inv.uncertain_fields:
            col = field_to_col.get(u_field)
            if col:
                c = ws.cell(row=row_idx, column=col)
                c.fill = UNCERTAIN_FILL
                c.comment = Comment("Flagged for review: missing, invalid, or low extraction confidence.", "InvoiceIQ")

        # Highlight manually corrected fields in green with original value audit comment
        for c_field, correction in inv.corrections.items():
            col = field_to_col.get(c_field)
            if col:
                c = ws.cell(row=row_idx, column=col)
                c.fill = CORRECTED_FILL
                c.comment = Comment(
                    f"Manually corrected (original extracted: {correction.extracted_value!r})",
                    correction.corrected_by or "Reviewer",
                )

    last_data_row = max(2, len(invoices) + 1)
    total_row = last_data_row + 1
    ws.cell(row=total_row, column=1, value="TOTAL").font = TOTAL_FONT
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=total_row, column=col_idx)
        cell.fill = TOTAL_FILL
        cell.border = TOTAL_BORDER
        if 11 <= col_idx <= 18 and invoices:
            col_ltr = get_column_letter(col_idx)
            cell.value = f"=SUM({col_ltr}2:{col_ltr}{last_data_row})"
            cell.font = TOTAL_FONT
            cell.number_format = CURRENCY_FORMAT

    if invoices:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{last_data_row}"
        val_range = f"T2:T{last_data_row}"
        ws.conditional_formatting.add(
            val_range, CellIsRule(operator="equal", formula=['"FAILED"'], fill=ERROR_FILL)
        )
        ws.conditional_formatting.add(
            val_range, CellIsRule(operator="equal", formula=['"WARNINGS"'], fill=WARNING_FILL)
        )
        ws.conditional_formatting.add(
            val_range, CellIsRule(operator="equal", formula=['"PASSED"'], fill=PASSED_FILL)
        )

    _auto_fit_columns(ws)


def _build_line_items_sheet(ws: Worksheet, invoices: list[InvoiceRecord]) -> None:
    headers = [
        "Invoice ID",
        "Line Item ID",
        "Source Page",
        "Vendor Name",
        "Invoice Number",
        "Description",
        "Normalized Description",
        "HSN / SAC",
        "Quantity",
        "Unit",
        "Unit Price",
        "Discount",
        "Taxable Value",
        "GST Rate %",
        "CGST",
        "SGST",
        "IGST",
        "Cess",
        "Line Total",
        "Expense Category",
    ]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))
    ws.freeze_panes = "A2"

    row_idx = 2
    for inv in invoices:
        for item in inv.line_items:
            ws.append(
                [
                    inv.invoice_id,
                    item.line_item_id,
                    item.page_number,
                    inv.vendor.name or "",
                    inv.invoice_number or "",
                    item.description,
                    item.normalized_description or "",
                    item.hsn_sac or "",
                    float(item.quantity),
                    item.unit or "",
                    _money_float(item.unit_price),
                    _money_float(item.discount),
                    _money_float(item.taxable_value),
                    float(item.gst_rate) if item.gst_rate is not None else None,
                    _money_float(item.cgst),
                    _money_float(item.sgst),
                    _money_float(item.igst),
                    _money_float(item.cess),
                    _money_float(item.total),
                    item.expense_category or "",
                ]
            )
            for col_idx in range(1, len(headers) + 1):
                cell = ws.cell(row=row_idx, column=col_idx)
                cell.border = THIN_BORDER
                if col_idx in (11, 12, 13, 15, 16, 17, 18, 19):
                    cell.number_format = CURRENCY_FORMAT
                elif col_idx == 14 and cell.value is not None:
                    cell.number_format = "0.00"
            row_idx += 1

    last_data_row = max(2, row_idx - 1)
    total_row = last_data_row + 1
    ws.cell(row=total_row, column=1, value="TOTAL").font = TOTAL_FONT
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=total_row, column=col_idx)
        cell.fill = TOTAL_FILL
        cell.border = TOTAL_BORDER
        if col_idx in (12, 13, 15, 16, 17, 18, 19) and row_idx > 2:
            col_ltr = get_column_letter(col_idx)
            cell.value = f"=SUM({col_ltr}2:{col_ltr}{last_data_row})"
            cell.font = TOTAL_FONT
            cell.number_format = CURRENCY_FORMAT

    if row_idx > 2:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{last_data_row}"
    _auto_fit_columns(ws)


def _build_gst_summary_sheet(ws: Worksheet, invoice_count: int, line_item_count: int) -> None:
    ws.append(["InvoiceIQ — GST & Reconciliation Summary", "", ""])
    ws.merge_cells("A1:C1")
    ws["A1"].font = Font(name="Calibri", size=14, bold=True, color="1F4E78")

    headers = ["Metric / Tax Head", "Formula / Amount", "Notes"]
    ws.append(headers)
    _style_header_row(ws, 2, 3)

    last_reg_row = max(2, invoice_count + 1)
    last_item_row = max(2, line_item_count + 1)

    rows = [
        ("Total Invoices in Register", f"=COUNTA('Invoice Register'!A2:A{last_reg_row})" if invoice_count else 0, "Excludes failed extractions"),
        ("Total Taxable Value", f"=SUM('Invoice Register'!K2:K{last_reg_row})" if invoice_count else 0, "Sum of Taxable Value across Invoice Register"),
        ("Total CGST", f"=SUM('Invoice Register'!L2:L{last_reg_row})" if invoice_count else 0, "Central GST (Intra-state)"),
        ("Total SGST / UTGST", f"=SUM('Invoice Register'!M2:M{last_reg_row})" if invoice_count else 0, "State / UT GST (Intra-state)"),
        ("Total IGST", f"=SUM('Invoice Register'!N2:N{last_reg_row})" if invoice_count else 0, "Integrated GST (Inter-state)"),
        ("Total Compensation Cess", f"=SUM('Invoice Register'!O2:O{last_reg_row})" if invoice_count else 0, "GST Compensation Cess"),
        ("Total Other Charges", f"=SUM('Invoice Register'!P2:P{last_reg_row})" if invoice_count else 0, "Freight, packing, insurance, etc."),
        ("Total Round Off", f"=SUM('Invoice Register'!Q2:Q{last_reg_row})" if invoice_count else 0, "Invoice rounding adjustments"),
        ("Total GST (CGST + SGST + IGST + Cess)", "=B5+B6+B7+B8", "Combined GST liability"),
        ("Grand Total (Invoice Register)", f"=SUM('Invoice Register'!R2:R{last_reg_row})" if invoice_count else 0, "Sum of Grand Total column"),
        ("Cross-Check: Register vs Tax Formula Variance", "=B12-(B4+B5+B6+B7+B8+B9+B10)", "Must be ₹0.00 when all invoices balance"),
        ("Cross-Check: Register vs Line Items Taxable Variance", f"=B4-SUM('Invoice Line Items'!M2:M{last_item_row})" if line_item_count else "=B4", "Compares Register Taxable Value to Line Items sum"),
    ]

    for idx, (label, formula, note) in enumerate(rows, start=3):
        ws.append([label, formula, note])
        c_lbl = ws.cell(row=idx, column=1)
        c_val = ws.cell(row=idx, column=2)
        c_note = ws.cell(row=idx, column=3)
        c_lbl.border = THIN_BORDER
        c_val.border = THIN_BORDER
        c_note.border = THIN_BORDER
        if idx == 3:
            c_val.number_format = "#,##0"
        else:
            c_val.number_format = CURRENCY_FORMAT
        if idx in (11, 12):
            c_lbl.font = TOTAL_FONT
            c_val.font = TOTAL_FONT
            c_lbl.fill = TOTAL_FILL
            c_val.fill = TOTAL_FILL

    ws.conditional_formatting.add(
        "B13:B14",
        CellIsRule(operator="notEqual", formula=["0"], fill=ERROR_FILL),
    )
    _auto_fit_columns(ws, min_width=18, max_width=52)


def _build_vendor_summary_sheet(ws: Worksheet, invoices: list[InvoiceRecord]) -> None:
    headers = [
        "Vendor GSTIN",
        "Vendor Name",
        "Invoice Count",
        "Taxable Value",
        "CGST",
        "SGST",
        "IGST",
        "Cess",
        "Grand Total",
        "Invoices With Findings",
    ]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))
    ws.freeze_panes = "A2"

    grouped: dict[tuple[str, str], dict[str, object]] = defaultdict(
        lambda: {
            "count": 0,
            "taxable": Decimal("0.00"),
            "cgst": Decimal("0.00"),
            "sgst": Decimal("0.00"),
            "igst": Decimal("0.00"),
            "cess": Decimal("0.00"),
            "total": Decimal("0.00"),
            "exceptions": 0,
        }
    )

    for inv in invoices:
        key = (inv.vendor.gstin or inv.vendor.gstin_raw or "MISSING", inv.vendor.name or "Unknown Vendor")
        agg = grouped[key]
        agg["count"] = int(agg["count"]) + 1
        agg["taxable"] = Decimal(agg["taxable"]) + inv.tax.taxable_value
        agg["cgst"] = Decimal(agg["cgst"]) + inv.tax.cgst
        agg["sgst"] = Decimal(agg["sgst"]) + inv.tax.sgst
        agg["igst"] = Decimal(agg["igst"]) + inv.tax.igst
        agg["cess"] = Decimal(agg["cess"]) + inv.tax.cess
        agg["total"] = Decimal(agg["total"]) + inv.tax.grand_total
        if inv.validation_errors:
            agg["exceptions"] = int(agg["exceptions"]) + 1

    row_idx = 2
    for (gstin, name), agg in sorted(grouped.items()):
        ws.append(
            [
                gstin,
                name,
                agg["count"],
                _money_float(Decimal(agg["taxable"])),
                _money_float(Decimal(agg["cgst"])),
                _money_float(Decimal(agg["sgst"])),
                _money_float(Decimal(agg["igst"])),
                _money_float(Decimal(agg["cess"])),
                _money_float(Decimal(agg["total"])),
                agg["exceptions"],
            ]
        )
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.border = THIN_BORDER
            if 4 <= col_idx <= 9:
                cell.number_format = CURRENCY_FORMAT
        row_idx += 1

    last_data_row = max(2, row_idx - 1)
    total_row = last_data_row + 1
    ws.cell(row=total_row, column=1, value="TOTAL").font = TOTAL_FONT
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=total_row, column=col_idx)
        cell.fill = TOTAL_FILL
        cell.border = TOTAL_BORDER
        if col_idx in (3, 10) and row_idx > 2:
            col_ltr = get_column_letter(col_idx)
            cell.value = f"=SUM({col_ltr}2:{col_ltr}{last_data_row})"
            cell.font = TOTAL_FONT
        elif 4 <= col_idx <= 9 and row_idx > 2:
            col_ltr = get_column_letter(col_idx)
            cell.value = f"=SUM({col_ltr}2:{col_ltr}{last_data_row})"
            cell.font = TOTAL_FONT
            cell.number_format = CURRENCY_FORMAT

    if row_idx > 2:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{last_data_row}"
    _auto_fit_columns(ws)


def _build_exceptions_sheet(ws: Worksheet, invoices: list[InvoiceRecord]) -> None:
    headers = [
        "Invoice ID",
        "Source File",
        "Invoice Number",
        "Vendor Name",
        "Severity",
        "Code",
        "Field",
        "Page",
        "Message",
        "Expected Value",
        "Actual Value",
        "Review Status",
    ]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))
    ws.freeze_panes = "A2"

    row_idx = 2
    for inv in invoices:
        if inv.status == InvoiceStatus.FAILED:
            ws.append(
                [
                    inv.invoice_id,
                    inv.source_filename,
                    inv.invoice_number or "",
                    inv.vendor.name or "",
                    FindingSeverity.ERROR.value,
                    "EXTRACTION_FAILED",
                    "",
                    "",
                    inv.failure_reason or "Extraction failed",
                    "",
                    "",
                    inv.review_status.value,
                ]
            )
            for col_idx in range(1, len(headers) + 1):
                c = ws.cell(row=row_idx, column=col_idx)
                c.border = THIN_BORDER
                if col_idx == 5:
                    c.fill = ERROR_FILL
            row_idx += 1
            continue

        for finding in inv.validation_errors:
            ws.append(
                [
                    inv.invoice_id,
                    inv.source_filename,
                    inv.invoice_number or "",
                    inv.vendor.name or "",
                    finding.severity.value,
                    finding.code,
                    finding.field or "",
                    finding.page_number or "",
                    finding.message,
                    finding.expected_value or "",
                    finding.actual_value or "",
                    inv.review_status.value,
                ]
            )
            for col_idx in range(1, len(headers) + 1):
                c = ws.cell(row=row_idx, column=col_idx)
                c.border = THIN_BORDER
                if col_idx == 5:
                    c.fill = ERROR_FILL if finding.severity == FindingSeverity.ERROR else WARNING_FILL
            row_idx += 1

    if row_idx > 2:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{row_idx - 1}"
    _auto_fit_columns(ws, min_width=12, max_width=55)


def _build_metadata_sheet(
    ws: Worksheet,
    batch: BatchRecord,
    invoices: list[InvoiceRecord],
    workbook_type: str,
) -> None:
    ws.append(["InvoiceIQ Processing Metadata", ""])
    ws.merge_cells("A1:B1")
    ws["A1"].font = Font(name="Calibri", size=14, bold=True, color="1F4E78")

    meta_rows = [
        ("Batch ID", batch.batch_id),
        ("Batch Name", batch.batch_name),
        ("Workbook Type", workbook_type),
        ("Batch Status", batch.status.value),
        ("Generated At (UTC)", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")),
        ("Total Files", batch.total_files),
        ("Completed Files", batch.completed_files),
        ("Failed Files", batch.failed_files),
        ("Invoices Requiring Review", batch.review_required),
        (
            "GST Compliance Disclaimer",
            "InvoiceIQ validates GSTIN format/checksum and invoice arithmetic only. It does not certify active GSTN registration status.",
        ),
    ]
    for r in meta_rows:
        ws.append(list(r))

    start_table_row = len(meta_rows) + 3
    headers = [
        "Invoice ID",
        "Source File",
        "Pages",
        "Extraction Provider",
        "Invoice Status",
        "Validation Status",
        "Review Status",
        "Uncertain Fields",
        "Corrections Count",
        "Failure Reason",
        "Updated At",
    ]
    for col_idx, h in enumerate(headers, start=1):
        ws.cell(row=start_table_row, column=col_idx, value=h)
    _style_header_row(ws, start_table_row, len(headers))

    for offset, inv in enumerate(invoices, start=1):
        r = start_table_row + offset
        vals = [
            inv.invoice_id,
            inv.source_filename,
            inv.page_count,
            inv.extraction_provider,
            inv.status.value,
            inv.validation_status.value,
            inv.review_status.value,
            ", ".join(inv.uncertain_fields),
            len(inv.corrections),
            inv.failure_reason or "",
            inv.updated_at.strftime("%Y-%m-%d %H:%M:%S"),
        ]
        for col_idx, v in enumerate(vals, start=1):
            c = ws.cell(row=r, column=col_idx, value=v)
            c.border = THIN_BORDER

    _auto_fit_columns(ws, min_width=14, max_width=55)
