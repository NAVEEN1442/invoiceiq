"""Multimodal OCR/extraction adapters for Amazon Bedrock (Free Plan) and Groq Vision.

Produces the same canonical `InvoiceRecord` schema as AWS Textract so all
downstream deterministic GSTIN, arithmetic, duplicate, review, and Excel
pipelines behave identically.
"""

from __future__ import annotations

import base64
import io
import json
import re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import boto3
from pydantic import BaseModel, ConfigDict, Field
from pypdf import PdfReader

from shared.config import get_settings
from shared.gst import resolve_state_code
from shared.schemas import (
    InvoiceRecord,
    InvoiceStatus,
    LineItem,
    PageAssociation,
    PartyInfo,
    TaxBreakdown,
)
from shared.utils import money, parse_indian_date, to_decimal

EXTRACTION_PROMPT = """You are an Indian GST invoice extraction engine.
Read the attached invoice document/image carefully and extract ALL visible fields into STRICT JSON ONLY (no markdown, no explanation).

Return this exact JSON shape:
{
  "vendor_name": string | null,
  "vendor_gstin": string | null,
  "buyer_name": string | null,
  "buyer_gstin": string | null,
  "invoice_number": string | null,
  "invoice_date": string | null,
  "due_date": string | null,
  "place_of_supply": string | null,
  "taxable_value": number | string | null,
  "cgst": number | string | null,
  "sgst": number | string | null,
  "igst": number | string | null,
  "cess": number | string | null,
  "other_charges": number | string | null,
  "round_off": number | string | null,
  "grand_total": number | string | null,
  "confidence": {
    "vendor.name": number,
    "vendor.gstin": number,
    "buyer.name": number,
    "buyer.gstin": number,
    "invoice_number": number,
    "invoice_date": number,
    "tax.grand_total": number
  },
  "line_items": [
    {
      "page_number": integer,
      "description": string,
      "hsn_sac": string | null,
      "quantity": number | string,
      "unit": string | null,
      "unit_price": number | string,
      "discount": number | string,
      "taxable_value": number | string,
      "gst_rate": number | string | null,
      "cgst": number | string,
      "sgst": number | string,
      "igst": number | string,
      "cess": number | string,
      "total": number | string
    }
  ]
}

Rules:
- Preserve GSTIN characters verbatim as printed even if they look suspicious.
- Copy monetary numbers accurately; do NOT recalculate or invent missing numbers.
- Confidence values must be between 0.0 and 1.0."""


class RawExtractedLineItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    page_number: int = 1
    description: str = ""
    hsn_sac: str | None = None
    quantity: Any = "1"
    unit: str | None = None
    unit_price: Any = "0"
    discount: Any = "0"
    taxable_value: Any = "0"
    gst_rate: Any = None
    cgst: Any = "0"
    sgst: Any = "0"
    igst: Any = "0"
    cess: Any = "0"
    total: Any = "0"


class RawExtractedInvoice(BaseModel):
    model_config = ConfigDict(extra="ignore")

    vendor_name: str | None = None
    vendor_gstin: str | None = None
    buyer_name: str | None = None
    buyer_gstin: str | None = None
    invoice_number: str | None = None
    invoice_date: str | None = None
    due_date: str | None = None
    place_of_supply: str | None = None
    taxable_value: Any = "0"
    cgst: Any = "0"
    sgst: Any = "0"
    igst: Any = "0"
    cess: Any = "0"
    other_charges: Any = "0"
    round_off: Any = "0"
    grand_total: Any = "0"
    confidence: dict[str, float] = Field(default_factory=dict)
    line_items: list[RawExtractedLineItem] = Field(default_factory=list)


def _strip_json_fences(text: str) -> str:
    cleaned = text.strip()
    match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL)
    if match:
        return match.group(1)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        return cleaned[start : end + 1]
    return cleaned


def _detect_page_count(file_bytes: bytes, filename: str) -> int:
    if filename.lower().endswith(".pdf"):
        try:
            return max(1, len(PdfReader(io.BytesIO(file_bytes)).pages))
        except Exception:
            return 1
    return 1


def _to_invoice_record(
    raw: RawExtractedInvoice,
    *,
    batch_id: str,
    invoice_id: str,
    source_file_key: str,
    source_filename: str,
    page_count: int,
    extraction_provider: str,
) -> InvoiceRecord:
    now = datetime.now(timezone.utc)
    line_items: list[LineItem] = []
    for idx, li in enumerate(raw.line_items, start=1):
        if not li.description.strip():
            continue
        qty = to_decimal(li.quantity, Decimal("1"))
        unit_price = money(li.unit_price)
        discount = money(li.discount)
        taxable = money(li.taxable_value) if li.taxable_value not in (None, "", 0, "0") else money((qty * unit_price) - discount)
        cgst = money(li.cgst)
        sgst = money(li.sgst)
        igst = money(li.igst)
        cess = money(li.cess)
        total = money(li.total) if li.total not in (None, "", 0, "0") else (taxable + cgst + sgst + igst + cess)
        gst_rate_str = str(li.gst_rate).replace("%", "").strip() if li.gst_rate is not None else ""
        gst_rate = to_decimal(gst_rate_str) if gst_rate_str else None

        line_items.append(
            LineItem(
                line_item_id=f"LINE-{idx:03d}",
                page_number=max(1, li.page_number),
                description=li.description.strip(),
                hsn_sac=li.hsn_sac.strip() if li.hsn_sac else None,
                quantity=qty,
                unit=li.unit.strip() if li.unit else None,
                unit_price=unit_price,
                discount=discount,
                taxable_value=taxable,
                gst_rate=gst_rate,
                cgst=cgst,
                sgst=sgst,
                igst=igst,
                cess=cess,
                total=total,
            )
        )

    norm_conf: dict[str, float] = {}
    for k, v in raw.confidence.items():
        if isinstance(v, (int, float)):
            norm_conf[k] = round(float(v) / 100.0 if v > 1.0 else float(v), 4)

    tax = TaxBreakdown(
        taxable_value=money(raw.taxable_value),
        cgst=money(raw.cgst),
        sgst=money(raw.sgst),
        igst=money(raw.igst),
        cess=money(raw.cess),
        other_charges=money(raw.other_charges),
        round_off=money(raw.round_off),
        grand_total=money(raw.grand_total),
    )

    pages = list(range(1, page_count + 1))
    return InvoiceRecord(
        batch_id=batch_id,
        invoice_id=invoice_id,
        source_file_key=source_file_key,
        source_filename=source_filename,
        page_count=page_count,
        source_pages=pages,
        page_associations=[
            PageAssociation(
                page_number=p,
                invoice_number_seen=raw.invoice_number if p == 1 else None,
                associated=True,
                uncertain=False,
            )
            for p in pages
        ],
        vendor=PartyInfo(
            name=raw.vendor_name.strip() if raw.vendor_name else None,
            gstin=raw.vendor_gstin.strip().upper() if raw.vendor_gstin else None,
            gstin_raw=raw.vendor_gstin.strip() if raw.vendor_gstin else None,
        ),
        buyer=PartyInfo(
            name=raw.buyer_name.strip() if raw.buyer_name else None,
            gstin=raw.buyer_gstin.strip().upper() if raw.buyer_gstin else None,
            gstin_raw=raw.buyer_gstin.strip() if raw.buyer_gstin else None,
        ),
        invoice_number=raw.invoice_number.strip() if raw.invoice_number else None,
        invoice_date=parse_indian_date(raw.invoice_date),
        due_date=parse_indian_date(raw.due_date),
        place_of_supply=raw.place_of_supply.strip() if raw.place_of_supply else None,
        place_of_supply_code=resolve_state_code(raw.place_of_supply),
        tax=tax,
        currency="INR",
        line_items=line_items,
        confidence=norm_conf,
        extraction_provider=extraction_provider,
        status=InvoiceStatus.EXTRACTED,
        created_at=now,
        updated_at=now,
    )


def extract_invoice_with_bedrock(
    file_bytes: bytes,
    *,
    batch_id: str,
    invoice_id: str,
    source_file_key: str,
    source_filename: str,
    region_name: str | None = None,
    model_id: str | None = None,
    bedrock_client: Any | None = None,
) -> tuple[InvoiceRecord, dict[str, Any]]:
    """Extract an Indian GST invoice (PDF/PNG/JPG) via Amazon Bedrock Converse API."""
    cfg = get_settings()
    client = bedrock_client or boto3.client(
        "bedrock-runtime", region_name=region_name or cfg.aws_region
    )
    resolved_model = model_id or cfg.bedrock_model_id
    ext = Path(source_filename).suffix.lower()

    if ext == ".pdf":
        media_block: dict[str, Any] = {
            "document": {
                "format": "pdf",
                "name": "invoice_document",
                "source": {"bytes": file_bytes},
            }
        }
    elif ext in (".png", ".jpg", ".jpeg"):
        img_fmt = "png" if ext == ".png" else "jpeg"
        media_block = {
            "image": {
                "format": img_fmt,
                "source": {"bytes": file_bytes},
            }
        }
    else:
        raise ValueError(f"Unsupported file extension for Bedrock extraction: {ext}")

    response = client.converse(
        modelId=resolved_model,
        messages=[
            {
                "role": "user",
                "content": [media_block, {"text": EXTRACTION_PROMPT}],
            }
        ],
        inferenceConfig={"temperature": 0.0, "maxTokens": 4096},
    )

    content_blocks = response.get("output", {}).get("message", {}).get("content", [])
    raw_text = "\n".join(b.get("text", "") for b in content_blocks if "text" in b)
    cleaned_json = _strip_json_fences(raw_text)
    parsed = RawExtractedInvoice.model_validate_json(cleaned_json)
    page_count = _detect_page_count(file_bytes, source_filename)

    record = _to_invoice_record(
        parsed,
        batch_id=batch_id,
        invoice_id=invoice_id,
        source_file_key=source_file_key,
        source_filename=source_filename,
        page_count=page_count,
        extraction_provider="bedrock",
    )
    raw_archive = {
        "provider": "bedrock",
        "model_id": resolved_model,
        "parsed": json.loads(parsed.model_dump_json()),
    }
    return record, raw_archive


def extract_invoice_with_groq_vision(
    file_bytes: bytes,
    *,
    batch_id: str,
    invoice_id: str,
    source_file_key: str,
    source_filename: str,
    api_key: str | None = None,
    model: str | None = None,
    client: Any | None = None,
) -> tuple[InvoiceRecord, dict[str, Any]]:
    """Extract an Indian GST invoice via Groq Vision (PNG/JPG) or Groq text (digital PDF)."""
    cfg = get_settings()
    resolved_key = api_key or cfg.groq_api_key
    if client is None:
        if not resolved_key:
            raise ValueError("GROQ_API_KEY is required for Groq Vision extraction")
        from groq import Groq

        client = Groq(api_key=resolved_key)

    resolved_model = model or cfg.groq_vision_model
    ext = Path(source_filename).suffix.lower()

    if ext in (".png", ".jpg", ".jpeg"):
        mime = "image/png" if ext == ".png" else "image/jpeg"
        b64 = base64.b64encode(file_bytes).decode("ascii")
        user_content: Any = [
            {"type": "text", "text": EXTRACTION_PROMPT},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
        ]
    elif ext == ".pdf":
        reader = PdfReader(io.BytesIO(file_bytes))
        pages_text = "\n\n".join(
            f"--- PAGE {idx} ---\n{page.extract_text() or ''}"
            for idx, page in enumerate(reader.pages, start=1)
        ).strip()
        if pages_text:
            user_content = f"{EXTRACTION_PROMPT}\n\nInvoice Text:\n{pages_text}"
        else:
            # Scanned PDF fallback: render pages with PyMuPDF if installed locally
            try:
                import fitz  # type: ignore[import-not-found]
            except ImportError as exc:
                raise ValueError(
                    "Scanned PDF has no text layer for Groq text mode; falling back to Bedrock/Textract"
                ) from exc
            doc = fitz.open(stream=file_bytes, filetype="pdf")
            content_parts: list[dict[str, Any]] = [{"type": "text", "text": EXTRACTION_PROMPT}]
            for page in doc:
                pix = page.get_pixmap(dpi=150)
                b64_img = base64.b64encode(pix.tobytes("png")).decode("ascii")
                content_parts.append(
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64_img}"}}
                )
            user_content = content_parts
    else:
        raise ValueError(f"Unsupported file extension for Groq Vision: {ext}")

    completion = client.chat.completions.create(
        model=resolved_model,
        temperature=0.0,
        messages=[{"role": "user", "content": user_content}],
    )
    raw_text = completion.choices[0].message.content or "{}"
    cleaned_json = _strip_json_fences(raw_text)
    parsed = RawExtractedInvoice.model_validate_json(cleaned_json)
    page_count = _detect_page_count(file_bytes, source_filename)

    record = _to_invoice_record(
        parsed,
        batch_id=batch_id,
        invoice_id=invoice_id,
        source_file_key=source_file_key,
        source_filename=source_filename,
        page_count=page_count,
        extraction_provider="groq_vision",
    )
    raw_archive = {
        "provider": "groq_vision",
        "model_id": resolved_model,
        "parsed": json.loads(parsed.model_dump_json()),
    }
    return record, raw_archive
