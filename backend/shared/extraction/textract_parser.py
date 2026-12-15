"""Parser for AWS Textract AnalyzeExpense / GetExpenseAnalysis responses.

Converts Textract `ExpenseDocuments` into InvoiceIQ's canonical `InvoiceRecord`
while preserving page numbers, confidence scores, GSTINs, and multi-page
continuation uncertainty flags.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from shared.gst import extract_gstins_from_text, resolve_state_code
from shared.schemas import (
    InvoiceRecord,
    InvoiceStatus,
    LineItem,
    PageAssociation,
    PartyInfo,
    TaxBreakdown,
)
from shared.utils import money, parse_indian_date, to_decimal


def _get_page_number(field: dict[str, Any], default_page: int) -> int:
    page = field.get("PageNumber")
    if isinstance(page, int) and page >= 1:
        return page
    return default_page


def _get_field_text(field: dict[str, Any]) -> str:
    val = field.get("ValueDetection") or {}
    return str(val.get("Text") or "").strip()


def _get_label_text(field: dict[str, Any]) -> str:
    lbl = field.get("LabelDetection") or {}
    return str(lbl.get("Text") or "").strip()


def _get_confidence(field: dict[str, Any]) -> float:
    val = field.get("ValueDetection") or {}
    conf = val.get("Confidence")
    if isinstance(conf, (int, float)):
        return round(float(conf) / 100.0 if conf > 1.0 else float(conf), 4)
    return 1.0


def _collect_block_text_by_page(doc: dict[str, Any], default_page: int) -> dict[int, list[str]]:
    pages: dict[int, list[str]] = {}
    for block in doc.get("Blocks") or []:
        if block.get("BlockType") == "LINE" and block.get("Text"):
            p = int(block.get("Page") or default_page)
            pages.setdefault(p, []).append(str(block["Text"]))
    return pages


def parse_expense_documents(
    response: dict[str, Any],
    *,
    batch_id: str,
    invoice_id: str,
    source_file_key: str,
    source_filename: str,
    extraction_provider: str = "textract",
) -> InvoiceRecord:
    """Parse an AWS Textract ExpenseDocuments payload into an InvoiceRecord.

    Note: Textract Expense Analysis returns one ExpenseDocument per page of a multi-page
    PDF without retaining cross-page context. Per InvoiceIQ v1 product boundaries
    (1 uploaded file = 1 invoice), this parser merges all ExpenseDocuments for the file,
    tracks source page numbers, and flags uncertain page continuations.
    """
    expense_docs: list[dict[str, Any]] = response.get("ExpenseDocuments") or []
    if not expense_docs:
        return InvoiceRecord(
            batch_id=batch_id,
            invoice_id=invoice_id,
            source_file_key=source_file_key,
            source_filename=source_filename,
            status=InvoiceStatus.FAILED,
            failure_reason="Textract returned zero ExpenseDocuments",
            extraction_provider=extraction_provider,
        )

    vendor = PartyInfo()
    buyer = PartyInfo()
    tax = TaxBreakdown()
    confidence: dict[str, float] = {}
    line_items: list[LineItem] = []

    invoice_number: str | None = None
    invoice_date_raw: str | None = None
    due_date_raw: str | None = None
    place_of_supply: str | None = None

    source_pages: list[int] = []
    page_associations: list[PageAssociation] = []
    all_text_lines: list[str] = []
    first_page_invoice_no: str | None = None

    for idx, doc in enumerate(expense_docs):
        doc_page = idx + 1
        doc_inv_number: str | None = None
        doc_pages_seen: set[int] = set()

        # Collect raw LINE blocks if provided
        block_lines = _collect_block_text_by_page(doc, doc_page)
        for p, lines in sorted(block_lines.items()):
            doc_pages_seen.add(p)
            all_text_lines.extend(lines)

        for field in doc.get("SummaryFields") or []:
            ftype = str((field.get("Type") or {}).get("Text") or "").upper()
            label = _get_label_text(field)
            value = _get_field_text(field)
            conf = _get_confidence(field)
            page_no = _get_page_number(field, doc_page)
            doc_pages_seen.add(page_no)

            if label or value:
                all_text_lines.append(f"{label}: {value}" if label else value)

            if not value:
                continue

            label_lower = label.lower()

            if ftype == "INVOICE_RECEIPT_ID":
                doc_inv_number = doc_inv_number or value
                if invoice_number is None:
                    invoice_number = value
                    confidence["invoice_number"] = conf
            elif ftype == "INVOICE_RECEIPT_DATE":
                if invoice_date_raw is None:
                    invoice_date_raw = value
                    confidence["invoice_date"] = conf
            elif ftype == "DUE_DATE":
                if due_date_raw is None:
                    due_date_raw = value
                    confidence["due_date"] = conf
            elif ftype in ("VENDOR_NAME", "NAME") and "buyer" not in label_lower and "bill to" not in label_lower:
                if vendor.name is None:
                    vendor.name = value
                    confidence["vendor.name"] = conf
            elif ftype == "RECEIVER_NAME" or (ftype == "NAME" and ("buyer" in label_lower or "bill to" in label_lower)):
                if buyer.name is None:
                    buyer.name = value
                    confidence["buyer.name"] = conf
            elif ftype in ("VENDOR_GST_NUMBER", "TAX_PAYER_ID"):
                if "buyer" in label_lower or "recipient" in label_lower:
                    if buyer.gstin_raw is None:
                        buyer.gstin_raw = value
                        buyer.gstin = value.upper()
                        confidence["buyer.gstin"] = conf
                else:
                    if vendor.gstin_raw is None:
                        vendor.gstin_raw = value
                        vendor.gstin = value.upper()
                        confidence["vendor.gstin"] = conf
            elif ftype == "SUBTOTAL":
                tax.taxable_value = money(value)
                confidence["tax.taxable_value"] = conf
            elif ftype == "TOTAL":
                tax.grand_total = money(value)
                confidence["tax.grand_total"] = conf
            elif ftype == "TAX":
                # Check label for Indian GST components
                if "cgst" in label_lower:
                    tax.cgst = money(value)
                    confidence["tax.cgst"] = conf
                elif "sgst" in label_lower or "utgst" in label_lower:
                    tax.sgst = money(value)
                    confidence["tax.sgst"] = conf
                elif "igst" in label_lower:
                    tax.igst = money(value)
                    confidence["tax.igst"] = conf
                elif "cess" in label_lower:
                    tax.cess = money(value)
                    confidence["tax.cess"] = conf
            elif ftype == "OTHER":
                if "place of supply" in label_lower:
                    place_of_supply = value
                    confidence["place_of_supply"] = conf
                elif "round" in label_lower:
                    tax.round_off = money(value)
                elif any(k in label_lower for k in ("freight", "shipping", "packing", "other charge")):
                    tax.other_charges = money(tax.other_charges + money(value))
                elif "cgst" in label_lower:
                    tax.cgst = money(value)
                    confidence["tax.cgst"] = conf
                elif "sgst" in label_lower or "utgst" in label_lower:
                    tax.sgst = money(value)
                    confidence["tax.sgst"] = conf
                elif "igst" in label_lower:
                    tax.igst = money(value)
                    confidence["tax.igst"] = conf
                elif "cess" in label_lower:
                    tax.cess = money(value)
                    confidence["tax.cess"] = conf
                elif "taxable" in label_lower and tax.taxable_value == Decimal("0.00"):
                    tax.taxable_value = money(value)
                    confidence["tax.taxable_value"] = conf

        # Parse line items for this ExpenseDocument
        for group in doc.get("LineItemGroups") or []:
            for li in group.get("LineItems") or []:
                item_fields: dict[str, tuple[str, float]] = {}
                item_page = doc_page
                for ef in li.get("LineItemExpenseFields") or []:
                    ef_type = str((ef.get("Type") or {}).get("Text") or "").upper()
                    ef_label = _get_label_text(ef).lower()
                    ef_val = _get_field_text(ef)
                    ef_conf = _get_confidence(ef)
                    item_page = _get_page_number(ef, item_page)
                    doc_pages_seen.add(item_page)
                    if not ef_val:
                        continue
                    key = ef_type
                    if ef_type == "OTHER":
                        if "hsn" in ef_label or "sac" in ef_label:
                            key = "HSN_SAC"
                        elif "cgst" in ef_label:
                            key = "CGST"
                        elif "sgst" in ef_label or "utgst" in ef_label:
                            key = "SGST"
                        elif "igst" in ef_label:
                            key = "IGST"
                        elif "cess" in ef_label:
                            key = "CESS"
                        elif "gst" in ef_label or "rate" in ef_label or "tax %" in ef_label:
                            key = "GST_RATE"
                        elif "discount" in ef_label:
                            key = "DISCOUNT"
                        elif "taxable" in ef_label:
                            key = "TAXABLE_VALUE"
                        elif "unit" == ef_label or "uom" in ef_label:
                            key = "UNIT"
                    item_fields[key] = (ef_val, ef_conf)

                desc = item_fields.get("ITEM", ("", 1.0))[0]
                if not desc:
                    continue

                qty = to_decimal(item_fields.get("QUANTITY", ("1", 1.0))[0], Decimal("1"))
                unit_price = money(item_fields.get("UNIT_PRICE", ("0", 1.0))[0])
                discount = money(item_fields.get("DISCOUNT", ("0", 1.0))[0])
                price_total = money(item_fields.get("PRICE", ("0", 1.0))[0])
                taxable_val = money(
                    item_fields.get("TAXABLE_VALUE", (str((qty * unit_price) - discount), 1.0))[0]
                )
                cgst_val = money(item_fields.get("CGST", ("0", 1.0))[0])
                sgst_val = money(item_fields.get("SGST", ("0", 1.0))[0])
                igst_val = money(item_fields.get("IGST", ("0", 1.0))[0])
                cess_val = money(item_fields.get("CESS", ("0", 1.0))[0])
                gst_rate_raw = item_fields.get("GST_RATE", ("", 1.0))[0].replace("%", "").strip()
                gst_rate = to_decimal(gst_rate_raw) if gst_rate_raw else None

                if price_total == Decimal("0.00"):
                    price_total = taxable_val + cgst_val + sgst_val + igst_val + cess_val

                item_conf = {
                    k.lower(): v for k, v in ((k, pair[1]) for k, pair in item_fields.items())
                }
                line_items.append(
                    LineItem(
                        line_item_id=f"LINE-{len(line_items) + 1:03d}",
                        page_number=item_page,
                        description=desc,
                        hsn_sac=item_fields.get("HSN_SAC", item_fields.get("PRODUCT_CODE", (None, 1.0)))[0],
                        quantity=qty,
                        unit=item_fields.get("UNIT", (None, 1.0))[0],
                        unit_price=unit_price,
                        discount=discount,
                        taxable_value=taxable_val,
                        gst_rate=gst_rate,
                        cgst=cgst_val,
                        sgst=sgst_val,
                        igst=igst_val,
                        cess=cess_val,
                        total=price_total,
                        confidence=item_conf,
                    )
                )

        effective_page = min(doc_pages_seen) if doc_pages_seen else doc_page
        for p in sorted(doc_pages_seen or {doc_page}):
            if p not in source_pages:
                source_pages.append(p)

        if idx == 0:
            first_page_invoice_no = doc_inv_number
            page_associations.append(
                PageAssociation(
                    page_number=effective_page,
                    invoice_number_seen=doc_inv_number,
                    associated=True,
                    uncertain=False,
                )
            )
        else:
            # Assess continuation page association
            uncertain = False
            reason = None
            if doc_inv_number and first_page_invoice_no and doc_inv_number.strip().upper() != first_page_invoice_no.strip().upper():
                uncertain = True
                reason = f"Page {effective_page} shows invoice number '{doc_inv_number}', differing from page 1 '{first_page_invoice_no}'"
            elif not doc_inv_number and not line_items:
                uncertain = True
                reason = f"Page {effective_page} has no invoice number or line items confirming continuation"
            page_associations.append(
                PageAssociation(
                    page_number=effective_page,
                    invoice_number_seen=doc_inv_number,
                    associated=True,
                    uncertain=uncertain,
                    reason=reason,
                )
            )

    # Fallback GSTIN extraction from all accumulated text lines
    full_text = "\n".join(all_text_lines)
    gstin_matches = extract_gstins_from_text(full_text)
    for gm in gstin_matches:
        if gm.role == "vendor" and not vendor.gstin_raw:
            vendor.gstin_raw = gm.value
            vendor.gstin = gm.value
        elif gm.role == "buyer" and not buyer.gstin_raw:
            buyer.gstin_raw = gm.value
            buyer.gstin = gm.value
    # Assign remaining unknown GSTINs in order of appearance
    for gm in gstin_matches:
        if gm.role == "unknown":
            if not vendor.gstin_raw:
                vendor.gstin_raw = gm.value
                vendor.gstin = gm.value
            elif not buyer.gstin_raw and gm.value != vendor.gstin_raw:
                buyer.gstin_raw = gm.value
                buyer.gstin = gm.value

    # Derive header tax values from line items if summary fields omitted itemized GST
    if line_items:
        if tax.taxable_value == Decimal("0.00"):
            tax.taxable_value = money(sum((li.taxable_value for li in line_items), Decimal("0.00")))
        if tax.cgst == Decimal("0.00"):
            tax.cgst = money(sum((li.cgst for li in line_items), Decimal("0.00")))
        if tax.sgst == Decimal("0.00"):
            tax.sgst = money(sum((li.sgst for li in line_items), Decimal("0.00")))
        if tax.igst == Decimal("0.00"):
            tax.igst = money(sum((li.igst for li in line_items), Decimal("0.00")))
        if tax.cess == Decimal("0.00"):
            tax.cess = money(sum((li.cess for li in line_items), Decimal("0.00")))

    if not place_of_supply:
        pos_match = re.search(r"Place\s+of\s+Supply\s*[:\-]?\s*([A-Za-z0-9\s,&\-]+)", full_text, re.IGNORECASE)
        if pos_match:
            place_of_supply = pos_match.group(1).strip().splitlines()[0].strip()

    now = datetime.now(timezone.utc)
    return InvoiceRecord(
        batch_id=batch_id,
        invoice_id=invoice_id,
        source_file_key=source_file_key,
        source_filename=source_filename,
        page_count=len(source_pages) or len(expense_docs),
        source_pages=sorted(source_pages) or [1],
        page_associations=page_associations,
        vendor=vendor,
        buyer=buyer,
        invoice_number=invoice_number,
        invoice_date=parse_indian_date(invoice_date_raw),
        due_date=parse_indian_date(due_date_raw),
        place_of_supply=place_of_supply,
        place_of_supply_code=resolve_state_code(place_of_supply),
        tax=tax,
        currency="INR",
        line_items=line_items,
        confidence=confidence,
        extraction_provider=extraction_provider,
        status=InvoiceStatus.EXTRACTED,
        created_at=now,
        updated_at=now,
    )
