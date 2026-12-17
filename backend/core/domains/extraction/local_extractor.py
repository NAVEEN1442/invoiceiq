"""Zero-AWS-cost local extractor for digital PDFs and Textract JSON fixtures.

Allows developing and validating the complete InvoiceIQ extraction, GSTIN,
arithmetic validation, and Excel pipeline locally before calling AWS Textract.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from domains.extraction.textract_parser import parse_expense_documents
from domains.gst import extract_gstins_from_text, resolve_state_code
from domains.schemas import (
    InvoiceRecord,
    InvoiceStatus,
    LineItem,
    PageAssociation,
    PartyInfo,
    TaxBreakdown,
)
from domains.utils import money, parse_indian_date, to_decimal


def _extract_label_value(text: str, patterns: list[str]) -> str | None:
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
        if match:
            val = match.group(1).strip()
            if val:
                return val
    return None


def _extract_money_label(text: str, labels: list[str]) -> Decimal | None:
    for label in labels:
        pattern = rf"^\s*(?:{label})\s*[:\-]?\s*(?:INR|Rs\.?|₹)?\s*([\-()]?\s*[\d,]+(?:\.\d{{1,2}})?\)?)\s*$"
        match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
        if match:
            return money(match.group(1))
    # Fallback anywhere on line (handles multi-column summary lines)
    for label in labels:
        pattern = rf"(?:{label})\s*[:\-]\s*(?:INR|Rs\.?|₹)?\s*([\-()]?\s*[\d,]+(?:\.\d{{1,2}})?\)?)"
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return money(match.group(1))
    return None


def _map_table_headers(header_row: list[str | None]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for idx, cell in enumerate(header_row):
        norm = re.sub(r"\s+", " ", (cell or "").strip().lower())
        if not norm:
            continue
        if any(k in norm for k in ("description", "item", "particular", "service")):
            mapping.setdefault("description", idx)
        elif "hsn" in norm or "sac" in norm:
            mapping.setdefault("hsn_sac", idx)
        elif norm in ("qty", "quantity") or "qty" in norm:
            mapping.setdefault("quantity", idx)
        elif norm in ("unit", "uom"):
            mapping.setdefault("unit", idx)
        elif any(k in norm for k in ("unit price", "rate/unit", "price/unit")) or norm == "rate":
            mapping.setdefault("unit_price", idx)
        elif "disc" in norm:
            mapping.setdefault("discount", idx)
        elif "taxable" in norm:
            mapping.setdefault("taxable_value", idx)
        elif "gst %" in norm or "gst rate" in norm or norm == "tax %":
            mapping.setdefault("gst_rate", idx)
        elif "cgst" in norm:
            mapping.setdefault("cgst", idx)
        elif "sgst" in norm or "utgst" in norm:
            mapping.setdefault("sgst", idx)
        elif "igst" in norm:
            mapping.setdefault("igst", idx)
        elif "cess" in norm:
            mapping.setdefault("cess", idx)
        elif any(k in norm for k in ("total", "amount", "line total")):
            mapping["total"] = idx
    return mapping


def _parse_pdf_locally(
    file_path: Path,
    *,
    batch_id: str,
    invoice_id: str,
    source_file_key: str,
) -> InvoiceRecord:
    page_texts: list[tuple[int, str]] = []
    line_items: list[LineItem] = []

    try:
        import pdfplumber
    except ImportError as exc:
        raise ImportError(
            "pdfplumber is required for local PDF extraction; install backend/requirements.txt or use cloud OCR providers"
        ) from exc

    with pdfplumber.open(file_path) as pdf:
        for page_idx, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""
            page_texts.append((page_idx, text))

            tables = page.extract_tables() or []
            for table in tables:
                if not table or len(table) < 2:
                    continue
                col_map = _map_table_headers(table[0])
                if "description" not in col_map:
                    continue

                for row in table[1:]:
                    if not row:
                        continue
                    desc = str(row[col_map["description"]] or "").replace("\n", " ").strip()
                    if not desc or desc.lower().startswith(("total", "sub total", "subtotal", "grand total")):
                        continue

                    def _cell(key: str, _row=row, _col_map=col_map) -> str:
                        idx = _col_map.get(key)
                        if idx is None or idx >= len(_row):
                            return ""
                        return str(_row[idx] or "").replace("\n", " ").strip()

                    qty = to_decimal(_cell("quantity"), Decimal(1))
                    unit_price = money(_cell("unit_price"))
                    discount = money(_cell("discount"))
                    taxable = money(_cell("taxable_value")) if _cell("taxable_value") else money((qty * unit_price) - discount)
                    gst_rate_str = _cell("gst_rate").replace("%", "").strip()
                    gst_rate = to_decimal(gst_rate_str) if gst_rate_str else None
                    cgst = money(_cell("cgst"))
                    sgst = money(_cell("sgst"))
                    igst = money(_cell("igst"))
                    cess = money(_cell("cess"))
                    total = money(_cell("total")) if _cell("total") else (taxable + cgst + sgst + igst + cess)

                    line_items.append(
                        LineItem(
                            line_item_id=f"LINE-{len(line_items) + 1:03d}",
                            page_number=page_idx,
                            description=desc,
                            hsn_sac=_cell("hsn_sac") or None,
                            quantity=qty,
                            unit=_cell("unit") or None,
                            unit_price=unit_price,
                            discount=discount,
                            taxable_value=taxable,
                            gst_rate=gst_rate,
                            cgst=cgst,
                            sgst=sgst,
                            igst=igst,
                            cess=cess,
                            total=total,
                            confidence={"description": 0.99, "taxable_value": 0.99, "total": 0.99},
                        )
                    )

    full_text = "\n".join(t for _, t in page_texts)
    if not full_text.strip():
        return InvoiceRecord(
            batch_id=batch_id,
            invoice_id=invoice_id,
            source_file_key=source_file_key,
            source_filename=file_path.name,
            status=InvoiceStatus.FAILED,
            failure_reason="PDF contains no extractable text (scanned PDF requires AWS Textract or OCR fixture)",
            extraction_provider="local_pdf",
        )

    vendor = PartyInfo()
    buyer = PartyInfo()
    confidence: dict[str, float] = {}

    vendor.name = _extract_label_value(
        full_text,
        [
            r"(?:Supplier|Vendor|Seller|From)\s*(?:Name)?\s*[:\-]\s*(.+)",
        ],
    )
    if vendor.name:
        confidence["vendor.name"] = 0.98

    buyer.name = _extract_label_value(
        full_text,
        [
            r"(?:Buyer|Customer|Bill\s*To|Recipient)\s*(?:Name)?\s*[:\-]\s*(.+)",
        ],
    )
    if buyer.name:
        confidence["buyer.name"] = 0.98

    # Extract GSTINs with context classification
    for gm in extract_gstins_from_text(full_text):
        if gm.role == "vendor" and not vendor.gstin_raw:
            vendor.gstin_raw = gm.value
            vendor.gstin = gm.value
            confidence["vendor.gstin"] = 0.98
        elif gm.role == "buyer" and not buyer.gstin_raw:
            buyer.gstin_raw = gm.value
            buyer.gstin = gm.value
            confidence["buyer.gstin"] = 0.98
    for gm in extract_gstins_from_text(full_text):
        if gm.role == "unknown":
            if not vendor.gstin_raw:
                vendor.gstin_raw = gm.value
                vendor.gstin = gm.value
                confidence["vendor.gstin"] = 0.90
            elif not buyer.gstin_raw and gm.value != vendor.gstin_raw:
                buyer.gstin_raw = gm.value
                buyer.gstin = gm.value
                confidence["buyer.gstin"] = 0.90

    invoice_number = _extract_label_value(
        full_text,
        [r"Invoice\s*(?:No\.?|Number|#)\s*[:\-]\s*([A-Z0-9\-\/]+)"],
    )
    if invoice_number:
        confidence["invoice_number"] = 0.99

    inv_date_raw = _extract_label_value(
        full_text,
        [r"Invoice\s*Date\s*[:\-]\s*([A-Za-z0-9,\-\/\s]+?)(?:\s{2,}|Due|$)"],
    )
    if inv_date_raw:
        confidence["invoice_date"] = 0.98

    due_date_raw = _extract_label_value(
        full_text,
        [r"Due\s*Date\s*[:\-]\s*([A-Za-z0-9,\-\/\s]+?)(?:\s{2,}|Place|$)"],
    )
    if due_date_raw:
        confidence["due_date"] = 0.97

    place_of_supply = _extract_label_value(
        full_text,
        [r"Place\s*of\s*Supply\s*[:\-]\s*(.+)"],
    )
    if place_of_supply:
        confidence["place_of_supply"] = 0.96

    taxable_val = _extract_money_label(full_text, [r"Taxable\s*(?:Value|Amount)", r"Sub\s*Total", r"Subtotal"])
    cgst_val = _extract_money_label(full_text, [r"Total\s*CGST", r"CGST(?:\s*@\s*[\d.]+%)?"])
    sgst_val = _extract_money_label(full_text, [r"Total\s*SGST", r"SGST(?:\s*@\s*[\d.]+%)?", r"UTGST"])
    igst_val = _extract_money_label(full_text, [r"Total\s*IGST", r"IGST(?:\s*@\s*[\d.]+%)?"])
    cess_val = _extract_money_label(full_text, [r"Total\s*Cess", r"GST\s*Cess", r"Cess"])
    other_val = _extract_money_label(full_text, [r"Other\s*Charges", r"Freight(?:\s*/\s*Packing)?", r"Shipping"])
    round_off_val = _extract_money_label(full_text, [r"Round\s*Off"])
    grand_total_val = _extract_money_label(full_text, [r"Grand\s*Total", r"Invoice\s*Total", r"Net\s*Payable"])

    tax = TaxBreakdown(
        taxable_value=taxable_val if taxable_val is not None else money(sum((li.taxable_value for li in line_items), Decimal("0.00"))),
        cgst=cgst_val if cgst_val is not None else money(sum((li.cgst for li in line_items), Decimal("0.00"))),
        sgst=sgst_val if sgst_val is not None else money(sum((li.sgst for li in line_items), Decimal("0.00"))),
        igst=igst_val if igst_val is not None else money(sum((li.igst for li in line_items), Decimal("0.00"))),
        cess=cess_val if cess_val is not None else money(sum((li.cess for li in line_items), Decimal("0.00"))),
        other_charges=other_val or Decimal("0.00"),
        round_off=round_off_val or Decimal("0.00"),
        grand_total=grand_total_val or Decimal("0.00"),
    )
    if grand_total_val is not None:
        confidence["tax.grand_total"] = 0.99

    # Assess multi-page associations
    page_associations: list[PageAssociation] = []
    for page_no, ptext in page_texts:
        seen_no = _extract_label_value(ptext, [r"Invoice\s*(?:No\.?|Number|#)\s*[:\-]\s*([A-Z0-9\-\/]+)"])
        if page_no == 1:
            page_associations.append(
                PageAssociation(page_number=1, invoice_number_seen=seen_no, associated=True, uncertain=False)
            )
        else:
            uncertain = False
            reason = None
            has_cont_cue = bool(re.search(r"continued|page\s+\d+\s+of\s+\d+", ptext, re.IGNORECASE))
            if seen_no and invoice_number and seen_no.upper() != invoice_number.upper():
                uncertain = True
                reason = f"Page {page_no} shows invoice number '{seen_no}' which differs from page 1 '{invoice_number}'"
            elif not seen_no and not has_cont_cue:
                uncertain = True
                reason = f"Page {page_no} lacks an explicit invoice number or continuation marker; verify page belongs to {invoice_number or file_path.name}"
            page_associations.append(
                PageAssociation(
                    page_number=page_no,
                    invoice_number_seen=seen_no,
                    associated=True,
                    uncertain=uncertain,
                    reason=reason,
                )
            )

    now = datetime.now(UTC)
    return InvoiceRecord(
        batch_id=batch_id,
        invoice_id=invoice_id,
        source_file_key=source_file_key,
        source_filename=file_path.name,
        page_count=len(page_texts),
        source_pages=[p for p, _ in page_texts],
        page_associations=page_associations,
        vendor=vendor,
        buyer=buyer,
        invoice_number=invoice_number,
        invoice_date=parse_indian_date(inv_date_raw),
        due_date=parse_indian_date(due_date_raw),
        place_of_supply=place_of_supply,
        place_of_supply_code=resolve_state_code(place_of_supply),
        tax=tax,
        currency="INR",
        line_items=line_items,
        confidence=confidence,
        extraction_provider="local_pdf",
        status=InvoiceStatus.EXTRACTED,
        created_at=now,
        updated_at=now,
    )


def extract_invoice_locally(
    file_path: Path,
    *,
    batch_id: str,
    invoice_id: str,
    source_file_key: str | None = None,
) -> InvoiceRecord:
    """Extract an invoice locally using a Textract JSON fixture if present, or pdfplumber for PDFs."""
    key = source_file_key or str(file_path)

    # Check for companion Textract response fixture (<filename>.textract.json)
    companion_json = Path(f"{file_path}.textract.json")
    if file_path.suffix.lower() == ".json":
        payload = json.loads(file_path.read_text(encoding="utf-8"))
        return parse_expense_documents(
            payload,
            batch_id=batch_id,
            invoice_id=invoice_id,
            source_file_key=key,
            source_filename=file_path.name,
            extraction_provider="textract_fixture",
        )
    if companion_json.exists():
        payload = json.loads(companion_json.read_text(encoding="utf-8"))
        return parse_expense_documents(
            payload,
            batch_id=batch_id,
            invoice_id=invoice_id,
            source_file_key=key,
            source_filename=file_path.name,
            extraction_provider="textract_fixture",
        )

    if file_path.suffix.lower() == ".pdf":
        try:
            return _parse_pdf_locally(
                file_path,
                batch_id=batch_id,
                invoice_id=invoice_id,
                source_file_key=key,
            )
        except Exception as exc:
            return InvoiceRecord(
                batch_id=batch_id,
                invoice_id=invoice_id,
                source_file_key=key,
                source_filename=file_path.name,
                status=InvoiceStatus.FAILED,
                failure_reason=f"Failed to parse PDF: {exc}",
                extraction_provider="local_pdf",
            )

    return InvoiceRecord(
        batch_id=batch_id,
        invoice_id=invoice_id,
        source_file_key=key,
        source_filename=file_path.name,
        status=InvoiceStatus.FAILED,
        failure_reason=(
            f"Unsupported offline extraction for '{file_path.suffix}' without a "
            "companion .textract.json fixture"
        ),
        extraction_provider="local",
    )
