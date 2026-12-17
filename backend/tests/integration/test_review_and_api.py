"""Tests for extended Milestone 2 validation rules, review workflow, optimistic locking, and FastAPI endpoints."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from domains.calculations import summarize_exceptions, validate_invoice
from domains.gst import compute_gstin_checksum
from domains.schemas import (
    InvoiceRecord,
    InvoiceStatus,
    LineItem,
    PartyInfo,
    ReviewStatus,
    TaxBreakdown,
    ValidationStatus,
)
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from services.local_api.app import create_app


def _valid_gstin(prefix14: str) -> str:
    return prefix14 + compute_gstin_checksum(prefix14)


def test_extended_validation_rules_and_exception_summary() -> None:
    inv = InvoiceRecord(
        batch_id="B-M2",
        invoice_id="INV-M2-1",
        source_file_key="m2.pdf",
        source_filename="m2.pdf",
        vendor=PartyInfo(name="Vendor", gstin=_valid_gstin("29AABCK4321L1Z")),
        buyer=PartyInfo(name="Buyer", gstin=_valid_gstin("29AADCA9981M1Z")),
        invoice_number="INV-900",
        invoice_date=date(2026, 12, 10),
        due_date=date(2026, 12, 5),  # Due date before invoice date
        place_of_supply="29 - Karnataka",
        tax=TaxBreakdown(
            taxable_value=Decimal("1000.00"),
            cgst=Decimal("90.00"),
            sgst=Decimal("90.00"),
            round_off=Decimal("2.50"),  # Excessive round-off (> 1.00)
            grand_total=Decimal("1182.50"),
        ),
        line_items=[
            LineItem(
                line_item_id="LINE-001",
                description="Widget",
                hsn_sac="12A",  # Invalid HSN/SAC
                quantity=Decimal(1),
                unit_price=Decimal("1000.00"),
                taxable_value=Decimal("1000.00"),
                cgst=Decimal("90.00"),
                sgst=Decimal("90.00"),
                total=Decimal("1180.00"),
                confidence={"description": 0.72},  # Low line-item confidence
            )
        ],
    )
    validate_invoice(inv)
    codes = {f.code for f in inv.validation_errors}
    assert "DUE_DATE_BEFORE_INVOICE_DATE" in codes
    assert "EXCESSIVE_ROUND_OFF" in codes
    assert "INVALID_HSN_SAC" in codes
    assert "LOW_CONFIDENCE_LINE_ITEM" in codes

    summary = summarize_exceptions([inv])
    assert summary.warning_count >= 4
    assert summary.invoices_requiring_review == 1


def test_end_to_end_api_review_optimistic_lock_and_exports(tmp_path: Path) -> None:
    sample_pdf = Path("sample-invoices/05_cess_and_missing_buyer_gstin.pdf")
    assert sample_pdf.exists(), "Run scripts/generate_sample_invoices.py first"

    app = create_app(store_dir=tmp_path / "store")
    client = TestClient(app)

    # 1. Create batch
    resp = client.post(
        "/api/v1/batches",
        json={"batch_name": "M2 Review Batch", "expected_files": 1, "batch_id": "BATCH-M2-001"},
    )
    assert resp.status_code == 201
    assert resp.json()["status"] == "UPLOADING"

    # Tenant isolation check
    other_tenant_resp = client.get("/api/v1/batches/BATCH-M2-001", headers={"X-Tenant-Id": "TENANT#OTHER"})
    assert other_tenant_resp.status_code == 404

    # 2. Upload sample invoice
    with sample_pdf.open("rb") as f:
        up_resp = client.post(
            "/api/v1/batches/BATCH-M2-001/uploads",
            files=[("files", (sample_pdf.name, f, "application/pdf"))],
        )
    assert up_resp.status_code == 200
    inv_id = up_resp.json()["uploaded"][0]["invoice_id"]

    # 3. Complete uploads & run extraction + validation + heuristic AI enrichment
    comp_resp = client.post(
        "/api/v1/batches/BATCH-M2-001/complete",
        json={"enable_ai": True},
    )
    assert comp_resp.status_code == 200
    assert comp_resp.json()["batch"]["status"] == "REVIEW_PENDING"
    assert comp_resp.json()["batch"]["review_required"] == 1

    # 4. Generate Draft Excel
    draft_resp = client.post("/api/v1/batches/BATCH-M2-001/exports")
    assert draft_resp.status_code == 202
    draft_id = draft_resp.json()["export_id"]

    # 5. Inspect invoice (missing Buyer GSTIN -> WARNINGS) & source file preview
    src_resp = client.get(f"/api/v1/invoices/{inv_id}/source")
    assert src_resp.status_code == 200
    assert src_resp.headers["content-type"].startswith("application/pdf")

    inv_resp = client.get(f"/api/v1/invoices/{inv_id}")
    assert inv_resp.status_code == 200
    inv_data = inv_resp.json()
    assert inv_data["validation_status"] == ValidationStatus.WARNINGS.value
    assert inv_data["ai_enriched"] is True
    assert inv_data["line_items"][0]["expense_category"] == "Motor Vehicles & Fleet"
    current_ver = inv_data["version"]

    # 6. Stale optimistic lock version -> 409 Conflict
    conflict_resp = client.patch(
        f"/api/v1/invoices/{inv_id}",
        json={"version": current_ver + 99, "updates": {"buyer.gstin": _valid_gstin("36AADCA9981M1Z")}},
    )
    assert conflict_resp.status_code == 409

    # 7. Apply manual correction with valid Buyer GSTIN -> re-validates to PASSED
    valid_buyer_gstin = _valid_gstin("36AADCA9981M1Z")
    patch_resp = client.patch(
        f"/api/v1/invoices/{inv_id}",
        json={
            "version": current_ver,
            "updates": {"buyer.gstin": valid_buyer_gstin},
            "corrected_by": "ravi_accounts",
            "reason": "Added verified Telangana buyer GSTIN",
        },
    )
    assert patch_resp.status_code == 200
    patched = patch_resp.json()
    assert patched["validation_status"] == ValidationStatus.PASSED.value
    assert patched["version"] == current_ver + 1
    assert patched["corrections"]["buyer.gstin"]["corrected_value"] == valid_buyer_gstin

    # 8. Approve invoice & complete batch review
    app_resp = client.post(
        f"/api/v1/invoices/{inv_id}/approve",
        json={"version": patched["version"]},
    )
    assert app_resp.status_code == 200
    assert app_resp.json()["review_status"] == ReviewStatus.APPROVED.value

    rev_comp = client.post("/api/v1/batches/BATCH-M2-001/review/complete")
    assert rev_comp.status_code == 200
    assert rev_comp.json()["status"] == "REVIEW_COMPLETED"

    # 9. Generate & download Final Excel
    final_resp = client.post("/api/v1/batches/BATCH-M2-001/exports/final")
    assert final_resp.status_code == 202
    final_id = final_resp.json()["export_id"]

    dl_resp = client.get(f"/api/v1/exports/{final_id}/download")
    assert dl_resp.status_code == 200
    downloaded_xlsx = tmp_path / "downloaded_final.xlsx"
    downloaded_xlsx.write_bytes(dl_resp.content)

    wb = load_workbook(downloaded_xlsx)
    ws_reg = wb["Invoice Register"]
    assert ws_reg["F2"].value == valid_buyer_gstin
    assert ws_reg["T2"].value == ValidationStatus.PASSED.value
    assert ws_reg["U2"].value == ReviewStatus.APPROVED.value
    assert wb["Invoice Line Items"]["T2"].value == "Motor Vehicles & Fleet"

    # Verify list exports includes both Draft and Final
    list_exp = client.get("/api/v1/batches/BATCH-M2-001/exports")
    assert list_exp.status_code == 200
    assert {e["export_id"] for e in list_exp.json()} == {draft_id, final_id}
    assert client.get(f"/api/v1/invoices/{inv_id}").json()["status"] == InvoiceStatus.FINALIZED.value
