"""Tests for Groq AI enrichment, privacy minimization, and financial guardrails."""

import json
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

from domains.enrichment import (
    apply_heuristic_enrichment,
    build_minimized_payload,
    enrich_invoice_with_groq,
)
from domains.gst import compute_gstin_checksum
from domains.schemas import InvoiceRecord, LineItem, PartyInfo, TaxBreakdown


def _valid_gstin(prefix14: str) -> str:
    return prefix14 + compute_gstin_checksum(prefix14)


def _sample_invoice() -> InvoiceRecord:
    return InvoiceRecord(
        batch_id="B-AI",
        invoice_id="INV-AI-1",
        source_file_key="inv.pdf",
        source_filename="inv.pdf",
        vendor=PartyInfo(name="Secret Vendor Pvt Ltd", gstin=_valid_gstin("29AABCK4321L1Z")),
        buyer=PartyInfo(name="Confidential Buyer LLP", gstin=_valid_gstin("29AADCA9981M1Z")),
        invoice_number="CONF-INV-9988",
        invoice_date=date(2026, 12, 1),
        tax=TaxBreakdown(
            taxable_value=Decimal("50000.00"),
            cgst=Decimal("4500.00"),
            sgst=Decimal("4500.00"),
            grand_total=Decimal("59000.00"),
        ),
        uncertain_fields=["vendor.gstin", "place_of_supply"],
        line_items=[
            LineItem(
                line_item_id="LINE-001",
                description="Managed Cloud Hosting (Nov 2026)",
                hsn_sac="998315",
                unit_price=Decimal("50000.00"),
                taxable_value=Decimal("50000.00"),
                total=Decimal("59000.00"),
            )
        ],
    )


def test_minimized_payload_excludes_confidential_fields() -> None:
    inv = _sample_invoice()
    payload = build_minimized_payload(inv)
    serialized = json.dumps(payload)

    assert "Secret Vendor" not in serialized
    assert "Confidential Buyer" not in serialized
    assert "CONF-INV-9988" not in serialized
    assert "29AABCK4321L1Z" not in serialized
    assert "59000" not in serialized
    assert "vendor.gstin" not in payload["uncertain_fields"]
    assert "place_of_supply" in payload["uncertain_fields"]
    assert payload["line_items"][0]["description"] == "Managed Cloud Hosting (Nov 2026)"


def test_groq_enrichment_normalizes_and_blocks_protected_suggestions() -> None:
    inv = _sample_invoice()
    llm_json = json.dumps(
        {
            "line_items": [
                {
                    "line_item_id": "LINE-001",
                    "normalized_description": "Managed Cloud Hosting",
                    "expense_category": "Cloud Infrastructure",
                }
            ],
            "suggestions": [
                {
                    "field": "vendor.gstin",
                    "suggested_value": "29ZZZZZ0000Z1Z5",
                    "rationale": "Should be filtered out by guardrail",
                    "confidence": 0.5,
                },
                {
                    "field": "place_of_supply",
                    "suggested_value": "29 - Karnataka",
                    "rationale": "Consistent with cloud service billing",
                    "confidence": 0.9,
                },
            ],
        }
    )

    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=llm_json))]
    )

    enriched = enrich_invoice_with_groq(inv, client=mock_client)
    assert enriched.ai_enriched is True
    assert enriched.line_items[0].normalized_description == "Managed Cloud Hosting"
    assert enriched.line_items[0].expense_category == "Cloud Infrastructure"
    # Guardrail blocks protected fields like vendor.gstin
    assert [s.field for s in enriched.ai_suggestions] == ["place_of_supply"]
    # Original GSTIN & totals untouched
    assert enriched.vendor.gstin == inv.vendor.gstin
    assert enriched.tax.grand_total == Decimal("59000.00")


def test_offline_heuristic_enrichment_fallback() -> None:
    inv = _sample_invoice()
    enriched = apply_heuristic_enrichment(inv)
    assert enriched.ai_enriched is True
    assert enriched.line_items[0].normalized_description == "Managed Cloud Hosting"
    assert enriched.line_items[0].expense_category == "IT & Software Services"
