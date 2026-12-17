"""Optional Groq AI enrichment with strict privacy minimization and financial guardrails.

Stage E of the InvoiceIQ pipeline:
- Normalizes inconsistent line-item descriptions
- Categorizes business expenses
- Produces advisory suggestions for ambiguous fields

Guardrails (per HLD Section 4.1):
- Never sends GSTINs, invoice numbers, party names, or monetary amounts to Groq.
- Never mutates GSTINs, invoice numbers, tax rates, or financial amounts.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Protocol

from pydantic import BaseModel, Field

from domains.schemas import AISuggestion, InvoiceRecord

DEFAULT_GROQ_MODEL = "llama-3.3-70b-versatile"

# Allowed advisory suggestion fields (never auto-applied; strictly advisory)
PROTECTED_FINANCIAL_FIELDS = frozenset(
    {
        "vendor.gstin",
        "buyer.gstin",
        "invoice_number",
        "tax.taxable_value",
        "tax.cgst",
        "tax.sgst",
        "tax.igst",
        "tax.cess",
        "tax.grand_total",
    }
)

_CATEGORY_RULES: list[tuple[tuple[str, ...], str]] = [
    (("cloud", "hosting", "saas", "software", "license", "firewall", "sla", "server", "data migration", "hypercare"), "IT & Software Services"),
    (("freight", "logistics", "cold chain", "shipping", "transport", "courier", "warehousing"), "Logistics & Freight"),
    (("audit", "consultancy", "advisory", "workshop", "legal", "accounting", "retainer"), "Professional & Consulting Services"),
    (("cnc", "milling", "hydraulic", "chuck", "appliance", "hardware", "switch", "laptop", "machinery", "tools"), "Equipment & Capital Goods"),
    (("vehicle", "suv", "car", "fleet", "auto"), "Motor Vehicles & Fleet"),
]


class LineItemEnrichment(BaseModel):
    line_item_id: str
    normalized_description: str
    expense_category: str


class GroqEnrichmentResponse(BaseModel):
    line_items: list[LineItemEnrichment] = Field(default_factory=list)
    suggestions: list[AISuggestion] = Field(default_factory=list)


class ChatCompletionsClient(Protocol):
    """Minimal protocol compatible with groq.Groq."""

    @property
    def chat(self) -> Any: ...


def build_minimized_payload(invoice: InvoiceRecord) -> dict[str, Any]:
    """Build a privacy-minimized payload excluding GSTINs, party names, and monetary amounts."""
    return {
        "line_items": [
            {
                "line_item_id": li.line_item_id,
                "description": li.description,
                "hsn_sac": li.hsn_sac,
            }
            for li in invoice.line_items
        ],
        "uncertain_fields": [
            f for f in invoice.uncertain_fields if f not in PROTECTED_FINANCIAL_FIELDS
        ],
        "validation_codes": [v.code for v in invoice.validation_errors],
    }


def _heuristic_normalize_description(raw: str) -> str:
    cleaned = re.sub(r"\s+", " ", raw).strip()
    # Strip trailing parenthetical billing period markers for canonical grouping
    cleaned = re.sub(r"\s*\([^)]*\)\s*$", "", cleaned).strip()
    return cleaned


def _heuristic_categorize(description: str, hsn_sac: str | None) -> str:
    lowered = description.lower()
    for keywords, category in _CATEGORY_RULES:
        if any(kw in lowered for kw in keywords):
            return category
    if hsn_sac:
        if hsn_sac.startswith("9983"):
            return "IT & Technical Services"
        if hsn_sac.startswith("9982"):
            return "Professional & Consulting Services"
        if hsn_sac.startswith("9965"):
            return "Logistics & Freight"
        if hsn_sac.startswith("8703"):
            return "Motor Vehicles & Fleet"
    return "General Operating Expense"


def apply_heuristic_enrichment(invoice: InvoiceRecord) -> InvoiceRecord:
    """Deterministic offline enrichment fallback when Groq API is disabled or unavailable."""
    for item in invoice.line_items:
        if not item.normalized_description:
            item.normalized_description = _heuristic_normalize_description(item.description)
        if not item.expense_category:
            item.expense_category = _heuristic_categorize(item.description, item.hsn_sac)
    invoice.ai_enriched = True
    return invoice


def enrich_invoice_with_groq(
    invoice: InvoiceRecord,
    *,
    api_key: str | None = None,
    model: str = DEFAULT_GROQ_MODEL,
    client: Any | None = None,
    fallback_to_heuristic: bool = True,
) -> InvoiceRecord:
    """Enrich line-item descriptions and categories using Groq API (or safe offline fallback)."""
    if not invoice.line_items and not invoice.uncertain_fields:
        return invoice

    resolved_key = api_key or os.getenv("GROQ_API_KEY")
    if client is None and not resolved_key:
        return apply_heuristic_enrichment(invoice) if fallback_to_heuristic else invoice

    if client is None:
        from groq import Groq

        client = Groq(api_key=resolved_key)

    minimized = build_minimized_payload(invoice)
    system_prompt = (
        "You are an Indian GST accounting assistant. "
        "Given anonymized line items (description + optional HSN/SAC), return strict JSON with:\n"
        '{"line_items": [{"line_item_id": str, "normalized_description": str, "expense_category": str}], '
        '"suggestions": [{"field": str, "suggested_value": str, "rationale": str, "confidence": float}]}\n'
        "Never invent GSTINs, invoice numbers, tax rates, or monetary values."
    )

    try:
        completion = client.chat.completions.create(
            model=model,
            temperature=0.1,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(minimized)},
            ],
        )
        raw_content = completion.choices[0].message.content or "{}"
        parsed = GroqEnrichmentResponse.model_validate_json(raw_content)

        by_id = {li.line_item_id: li for li in parsed.line_items}
        for item in invoice.line_items:
            enr = by_id.get(item.line_item_id)
            if enr:
                item.normalized_description = enr.normalized_description.strip()
                item.expense_category = enr.expense_category.strip()
            else:
                item.normalized_description = item.normalized_description or _heuristic_normalize_description(item.description)
                item.expense_category = item.expense_category or _heuristic_categorize(item.description, item.hsn_sac)

        # Keep only non-financial advisory suggestions (guardrail against LLM hallucinations)
        safe_suggestions = [
            s for s in parsed.suggestions if s.field not in PROTECTED_FINANCIAL_FIELDS
        ]
        invoice.ai_suggestions = safe_suggestions
        invoice.ai_enriched = True
        return invoice
    except Exception:
        if fallback_to_heuristic:
            return apply_heuristic_enrichment(invoice)
        raise
