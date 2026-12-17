"""Tests for Free-Plan Bedrock Converse and Groq Vision invoice extraction."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from domains.calculations import validate_invoice
from domains.gst import compute_gstin_checksum
from domains.schemas import BatchRecord, InvoiceRecord, InvoiceStatus, ValidationStatus
from infra.config import resolve_ocr_chain
from infra.ocr import (
    extract_invoice_with_bedrock,
    extract_invoice_with_groq_vision,
    extract_with_fallback,
)
from services.extraction.textract_completion.handler import lambda_handler as completion_handler
from services.invoices.starter.handler import lambda_handler as starter_handler


def _valid_gstin(prefix14: str) -> str:
    return prefix14 + compute_gstin_checksum(prefix14)


def _sample_llm_json() -> str:
    v_gstin = _valid_gstin("29AABCK4321L1Z")
    b_gstin = _valid_gstin("29AADCA9981M1Z")
    return json.dumps(
        {
            "vendor_name": "Kaveri Cloud Systems Pvt Ltd",
            "vendor_gstin": v_gstin,
            "buyer_name": "Apex Retail Solutions LLP",
            "buyer_gstin": b_gstin,
            "invoice_number": "KCS/2026/001",
            "invoice_date": "14/12/2026",
            "due_date": "28/12/2026",
            "place_of_supply": "29 - Karnataka",
            "taxable_value": 10000,
            "cgst": 900,
            "sgst": 900,
            "igst": 0,
            "cess": 0,
            "other_charges": 0,
            "round_off": 0,
            "grand_total": 11800,
            "confidence": {
                "vendor.name": 0.98,
                "vendor.gstin": 0.97,
                "invoice_number": 0.99,
                "invoice_date": 0.96,
                "tax.grand_total": 0.99,
            },
            "line_items": [
                {
                    "page_number": 1,
                    "description": "Cloud Hosting",
                    "hsn_sac": "998315",
                    "quantity": 1,
                    "unit": "MON",
                    "unit_price": 10000,
                    "discount": 0,
                    "taxable_value": 10000,
                    "gst_rate": 18,
                    "cgst": 900,
                    "sgst": 900,
                    "igst": 0,
                    "cess": 0,
                    "total": 11800,
                }
            ],
        }
    )


def test_bedrock_converse_extracts_png_and_validates() -> None:
    mock_bedrock = MagicMock()
    mock_bedrock.converse.return_value = {
        "output": {"message": {"content": [{"text": f"```json\n{_sample_llm_json()}\n```"}]}}
    }

    png_path = Path("sample-invoices/04_scanned_invalid_gstin_tax_mismatch.png")
    assert png_path.exists()

    record, archive = extract_invoice_with_bedrock(
        png_path.read_bytes(),
        batch_id="B-BEDROCK",
        invoice_id="INV-B1",
        source_file_key="uploads/scan.png",
        source_filename="scan.png",
        bedrock_client=mock_bedrock,
    )
    validated = validate_invoice(record)
    assert validated.extraction_provider == "bedrock"
    assert validated.validation_status == ValidationStatus.PASSED
    assert validated.tax.grand_total == Decimal("11800.00")
    assert archive["provider"] == "bedrock"
    mock_bedrock.converse.assert_called_once()


def test_groq_vision_extracts_png_and_pdf() -> None:
    mock_groq = MagicMock()
    mock_groq.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=_sample_llm_json()))]
    )

    png_path = Path("sample-invoices/04_scanned_invalid_gstin_tax_mismatch.png")
    record, archive = extract_invoice_with_groq_vision(
        png_path.read_bytes(),
        batch_id="B-GROQ",
        invoice_id="INV-G1",
        source_file_key="uploads/scan.png",
        source_filename="scan.png",
        api_key="test-key",
        client=mock_groq,
    )
    assert record.extraction_provider == "groq_vision"
    assert record.invoice_number == "KCS/2026/001"
    assert archive["provider"] == "groq_vision"

    pdf_path = Path("sample-invoices/01_intra_state_it_services.pdf")
    pdf_record, _ = extract_invoice_with_groq_vision(
        pdf_path.read_bytes(),
        batch_id="B-GROQ",
        invoice_id="INV-G2",
        source_file_key="uploads/inv1.pdf",
        source_filename="inv1.pdf",
        api_key="test-key",
        client=mock_groq,
    )
    assert pdf_record.page_count == 1
    assert len(pdf_record.line_items) == 1


def test_invoice_starter_free_plan_bedrock_mode(monkeypatch: object) -> None:
    monkeypatch.setenv("OCR_PROVIDER", "bedrock")  # type: ignore[attr-defined]
    monkeypatch.setenv("ENABLE_AI", "false")  # type: ignore[attr-defined]

    mock_bedrock = MagicMock()
    mock_bedrock.converse.return_value = {
        "output": {"message": {"content": [{"text": _sample_llm_json()}]}}
    }
    mock_sfn = MagicMock()

    saved_invoices: dict[tuple[str, str], InvoiceRecord] = {}
    saved_s3: dict[str, bytes] = {
        "private/TENANT#1/B-FP/uploads/scan.png": Path(
            "sample-invoices/04_scanned_invalid_gstin_tax_mismatch.png"
        ).read_bytes()
    }
    batch = BatchRecord(tenant_id="TENANT#1", batch_id="B-FP", batch_name="Free Plan Batch", total_files=1)

    class _Store:
        documents_bucket = "bkt"

        def get_invoice(self, invoice_id: str, *, batch_id: str | None = None) -> InvoiceRecord | None:
            return saved_invoices.get((batch_id or "", invoice_id))

        def save_invoice(self, inv: InvoiceRecord) -> InvoiceRecord:
            saved_invoices[(inv.batch_id, inv.invoice_id)] = inv
            return inv

        def get_object_bytes(self, key: str) -> bytes:
            return saved_s3[key]

        def put_json_object(self, key: str, payload: dict) -> None:
            saved_s3[key] = json.dumps(payload).encode("utf-8")

        def increment_batch_counters(
            self, tenant_id: str, batch_id: str, *, completed_delta: int = 0, failed_delta: int = 0, review_required_delta: int = 0
        ) -> None:
            batch.completed_files += completed_delta
            batch.failed_files += failed_delta
            batch.review_required += review_required_delta

    res = starter_handler(
        {
            "TaskToken": "tok-fp-1",
            "tenant_id": "TENANT#1",
            "batch_id": "B-FP",
            "invoice_id": "INV-FP-1",
            "source_file_key": "private/TENANT#1/B-FP/uploads/scan.png",
            "source_filename": "scan.png",
        },
        store=_Store(),
        sfn_client=mock_sfn,
        bedrock_client=mock_bedrock,
    )
    assert res["provider"] == "bedrock"
    assert res["status"] == InvoiceStatus.READY_FOR_REVIEW.value
    assert batch.completed_files == 1
    mock_sfn.send_task_success.assert_called_once()


def test_fallback_chain_groq_to_bedrock_and_textract_handoff(monkeypatch: object) -> None:
    monkeypatch.setenv("OCR_PROVIDER", "auto")  # type: ignore[attr-defined]
    monkeypatch.setenv("OCR_FALLBACK_ORDER", "groq,bedrock,textract")  # type: ignore[attr-defined]
    assert resolve_ocr_chain(include_local=False) == ["groq", "bedrock", "textract"]

    png_bytes = Path("sample-invoices/04_scanned_invalid_gstin_tax_mismatch.png").read_bytes()

    # 1. Groq errors -> seamlessly falls back to Bedrock
    failing_groq = MagicMock()
    failing_groq.chat.completions.create.side_effect = RuntimeError("Groq rate limit")
    ok_bedrock = MagicMock()
    ok_bedrock.converse.return_value = {
        "output": {"message": {"content": [{"text": _sample_llm_json()}]}}
    }

    rec, meta = extract_with_fallback(
        batch_id="B-FB",
        invoice_id="INV-FB-1",
        source_file_key="uploads/scan.png",
        source_filename="scan.png",
        file_bytes=png_bytes,
        include_local=False,
        defer_async_textract=True,
        groq_api_key="test-key",
        groq_client=failing_groq,
        bedrock_client=ok_bedrock,
    )
    assert rec is not None
    assert rec.extraction_provider == "bedrock"
    assert meta["provider"] == "bedrock"
    assert any("Groq rate limit" in a for a in meta["attempts"])

    # 2. Groq skipped (no key) + Bedrock AccessDenied -> defers cleanly to async Textract
    failing_bedrock = MagicMock()
    failing_bedrock.converse.side_effect = RuntimeError("AccessDeniedException: review required")
    rec2, meta2 = extract_with_fallback(
        batch_id="B-FB",
        invoice_id="INV-FB-2",
        source_file_key="uploads/scan.png",
        source_filename="scan.png",
        file_bytes=png_bytes,
        include_local=False,
        defer_async_textract=True,
        groq_api_key="",
        bedrock_client=failing_bedrock,
    )
    assert rec2 is None
    assert meta2["defer_async_textract"] is True
    assert len(meta2["attempts"]) == 2

    # 3. All providers fail -> returns FAILED record with aggregated failure_reason
    failing_textract = MagicMock()
    failing_textract.analyze_expense_bytes.side_effect = RuntimeError("Textract requires Paid Plan")
    rec3, meta3 = extract_with_fallback(
        batch_id="B-FB",
        invoice_id="INV-FB-3",
        source_file_key="uploads/scan.png",
        source_filename="scan.png",
        file_bytes=png_bytes,
        include_local=False,
        defer_async_textract=False,
        groq_api_key="",
        bedrock_client=failing_bedrock,
        textract_client=failing_textract,
    )
    assert rec3 is not None
    assert rec3.status == InvoiceStatus.FAILED
    assert "AccessDeniedException" in (rec3.failure_reason or "")
    assert "Textract requires Paid Plan" in (rec3.failure_reason or "")
    assert meta3["provider"] == "failed"


def test_textract_start_and_completion_silent_fallback_to_bedrock_and_groq(
    monkeypatch: object,
) -> None:
    monkeypatch.setenv("OCR_PROVIDER", "auto")  # type: ignore[attr-defined]
    monkeypatch.setenv("OCR_FALLBACK_ORDER", "textract,bedrock,groq")  # type: ignore[attr-defined]
    monkeypatch.setenv("GROQ_API_KEY", "test-groq-key")  # type: ignore[attr-defined]
    monkeypatch.setenv("ENABLE_AI", "false")  # type: ignore[attr-defined]

    png_bytes = Path("sample-invoices/04_scanned_invalid_gstin_tax_mismatch.png").read_bytes()

    class _FakeStore:
        documents_bucket = "bkt"

        def __init__(self) -> None:
            self.invoices: dict[str, InvoiceRecord] = {}
            self.s3: dict[str, bytes] = {"uploads/scan.png": png_bytes}
            self.jobs: dict[str, dict] = {
                "job-fail-1": {
                    "textract_job_id": "job-fail-1",
                    "task_token": "tok-comp-1",
                    "tenant_id": "T1",
                    "batch_id": "B1",
                    "invoice_id": "INV-COMP-1",
                    "source_file_key": "uploads/scan.png",
                    "source_filename": "scan.png",
                    "status": "IN_PROGRESS",
                }
            }
            self.completed = 0

        def get_invoice(self, invoice_id: str, *, batch_id: str | None = None) -> InvoiceRecord | None:
            return self.invoices.get(invoice_id)

        def save_invoice(self, inv: InvoiceRecord) -> InvoiceRecord:
            self.invoices[inv.invoice_id] = inv
            return inv

        def get_object_bytes(self, key: str) -> bytes:
            return self.s3[key]

        def put_json_object(self, key: str, payload: dict) -> None:
            self.s3[key] = json.dumps(payload).encode("utf-8")

        def increment_batch_counters(self, *args: object, **kwargs: object) -> None:
            self.completed += int(kwargs.get("completed_delta", 0))

        def claim_textract_job(self, job_id: str, status: str) -> dict | None:
            job = self.jobs.get(job_id)
            if not job or job["status"] != "IN_PROGRESS":
                return None
            job["status"] = status
            return dict(job)

    # Case A: StartExpenseAnalysis fails -> Bedrock fails -> Groq succeeds silently
    store_a = _FakeStore()
    sfn_a = MagicMock()
    failing_tx = MagicMock()
    failing_tx.start_expense_analysis_s3.side_effect = RuntimeError("Textract throttled")
    failing_bedrock = MagicMock()
    failing_bedrock.converse.side_effect = RuntimeError("Bedrock unavailable")
    ok_groq = MagicMock()
    ok_groq.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=_sample_llm_json()))]
    )

    res_a = starter_handler(
        {
            "TaskToken": "tok-a",
            "tenant_id": "T1",
            "batch_id": "B1",
            "invoice_id": "INV-A",
            "source_file_key": "uploads/scan.png",
            "source_filename": "scan.png",
        },
        store=store_a,
        textract_client=failing_tx,
        sfn_client=sfn_a,
        bedrock_client=failing_bedrock,
        groq_client=ok_groq,
    )
    assert res_a["provider"] == "groq_vision"
    assert res_a["status"] == InvoiceStatus.READY_FOR_REVIEW.value
    sfn_a.send_task_success.assert_called_once()

    # Case B: Async Textract completes with Status=FAILED -> Bedrock succeeds silently
    store_b = _FakeStore()
    sfn_b = MagicMock()
    ok_bedrock = MagicMock()
    ok_bedrock.converse.return_value = {
        "output": {"message": {"content": [{"text": _sample_llm_json()}]}}
    }

    res_b = completion_handler(
        {"Records": [{"body": json.dumps({"Message": json.dumps({"JobId": "job-fail-1", "Status": "FAILED"})})}]},
        store=store_b,
        textract_client=failing_tx,
        sfn_client=sfn_b,
        bedrock_client=ok_bedrock,
        groq_client=ok_groq,
    )
    assert res_b == {"processed": 1, "skipped_duplicates": 0}
    assert store_b.invoices["INV-COMP-1"].extraction_provider == "bedrock"
    assert store_b.invoices["INV-COMP-1"].status == InvoiceStatus.READY_FOR_REVIEW
    sfn_b.send_task_success.assert_called_once()
