"""Tests for Textract parser, pagination, Excel generation, and 5-invoice end-to-end batch."""

from pathlib import Path
from unittest.mock import MagicMock

from domains.calculations import validate_invoice
from domains.exports import generate_excel_workbook
from domains.extraction import parse_expense_documents
from domains.gst import compute_gstin_checksum
from domains.schemas import FieldCorrection, InvoiceStatus, ValidationStatus
from infra.aws.textract import TextractClient
from infra.ocr import process_batch_directory
from openpyxl import load_workbook


def _valid_gstin(prefix14: str) -> str:
    return prefix14 + compute_gstin_checksum(prefix14)


def test_multipage_textract_conflicting_invoice_number_flags_uncertainty() -> None:
    v_gstin = _valid_gstin("27AABCS8123D1Z")
    b_gstin = _valid_gstin("27AADCA9981M1Z")
    payload = {
        "ExpenseDocuments": [
            {
                "ExpenseIndex": 1,
                "SummaryFields": [
                    {"Type": {"Text": "VENDOR_NAME"}, "ValueDetection": {"Text": "Acme Tech", "Confidence": 98.0}, "PageNumber": 1},
                    {"Type": {"Text": "VENDOR_GST_NUMBER"}, "ValueDetection": {"Text": v_gstin, "Confidence": 96.0}, "PageNumber": 1},
                    {"Type": {"Text": "TAX_PAYER_ID"}, "LabelDetection": {"Text": "Buyer GSTIN"}, "ValueDetection": {"Text": b_gstin, "Confidence": 96.0}, "PageNumber": 1},
                    {"Type": {"Text": "INVOICE_RECEIPT_ID"}, "ValueDetection": {"Text": "INV-101", "Confidence": 99.0}, "PageNumber": 1},
                    {"Type": {"Text": "INVOICE_RECEIPT_DATE"}, "ValueDetection": {"Text": "10/12/2026", "Confidence": 99.0}, "PageNumber": 1},
                    {"Type": {"Text": "SUBTOTAL"}, "ValueDetection": {"Text": "10000.00", "Confidence": 99.0}, "PageNumber": 1},
                    {"Type": {"Text": "TAX"}, "LabelDetection": {"Text": "CGST"}, "ValueDetection": {"Text": "900.00", "Confidence": 99.0}, "PageNumber": 1},
                    {"Type": {"Text": "TAX"}, "LabelDetection": {"Text": "SGST"}, "ValueDetection": {"Text": "900.00", "Confidence": 99.0}, "PageNumber": 1},
                    {"Type": {"Text": "TOTAL"}, "ValueDetection": {"Text": "11800.00", "Confidence": 99.0}, "PageNumber": 1},
                ],
                "LineItemGroups": [],
            },
            {
                "ExpenseIndex": 2,
                "SummaryFields": [
                    {"Type": {"Text": "INVOICE_RECEIPT_ID"}, "ValueDetection": {"Text": "INV-999", "Confidence": 95.0}, "PageNumber": 2},
                ],
                "LineItemGroups": [
                    {
                        "LineItems": [
                            {
                                "LineItemExpenseFields": [
                                    {"Type": {"Text": "ITEM"}, "ValueDetection": {"Text": "Support", "Confidence": 97.0}, "PageNumber": 2},
                                    {"Type": {"Text": "QUANTITY"}, "ValueDetection": {"Text": "1", "Confidence": 99.0}, "PageNumber": 2},
                                    {"Type": {"Text": "UNIT_PRICE"}, "ValueDetection": {"Text": "10000.00", "Confidence": 99.0}, "PageNumber": 2},
                                    {"Type": {"Text": "OTHER"}, "LabelDetection": {"Text": "CGST"}, "ValueDetection": {"Text": "900.00", "Confidence": 99.0}, "PageNumber": 2},
                                    {"Type": {"Text": "OTHER"}, "LabelDetection": {"Text": "SGST"}, "ValueDetection": {"Text": "900.00", "Confidence": 99.0}, "PageNumber": 2},
                                    {"Type": {"Text": "PRICE"}, "ValueDetection": {"Text": "11800.00", "Confidence": 99.0}, "PageNumber": 2},
                                ]
                            }
                        ]
                    }
                ],
            },
        ]
    }
    rec = parse_expense_documents(
        payload,
        batch_id="B1",
        invoice_id="INV-1",
        source_file_key="multi.pdf",
        source_filename="multi.pdf",
    )
    validated = validate_invoice(rec)
    assert validated.page_count == 2
    assert validated.line_items[0].page_number == 2
    assert any(f.code == "UNCERTAIN_PAGE_ASSOCIATION" for f in validated.validation_errors)


def test_textract_client_follows_next_token() -> None:
    client = TextractClient.__new__(TextractClient)
    client.region_name = "us-east-1"
    mock_boto = MagicMock()
    mock_boto.get_expense_analysis.side_effect = [
        {"JobStatus": "SUCCEEDED", "DocumentMetadata": {"Pages": 2}, "ExpenseDocuments": [{"ExpenseIndex": 1}], "NextToken": "tok-2"},
        {"JobStatus": "SUCCEEDED", "ExpenseDocuments": [{"ExpenseIndex": 2}]},
    ]
    client._client = mock_boto

    result = client.get_all_expense_analysis("job-123")
    assert len(result["ExpenseDocuments"]) == 2
    assert mock_boto.get_expense_analysis.call_count == 2


def test_end_to_end_sample_invoices_and_excel_generation(tmp_path: Path) -> None:
    sample_dir = Path("sample-invoices")
    assert sample_dir.exists(), "Run scripts/generate_sample_invoices.py first"

    batch, invoices = process_batch_directory(sample_dir, batch_id="BATCH-2026-001")
    assert batch.total_files == 5
    assert batch.completed_files == 5
    assert batch.failed_files == 0
    assert batch.review_required == 2

    by_name = {inv.source_filename: inv for inv in invoices}
    assert by_name["01_intra_state_it_services.pdf"].validation_status == ValidationStatus.PASSED
    assert by_name["02_inter_state_manufacturing.pdf"].validation_status == ValidationStatus.PASSED
    assert by_name["03_multipage_consultancy.pdf"].page_count == 2
    assert {li.page_number for li in by_name["03_multipage_consultancy.pdf"].line_items} == {1, 2}
    assert by_name["04_scanned_invalid_gstin_tax_mismatch.png"].validation_status == ValidationStatus.FAILED
    assert by_name["04_scanned_invalid_gstin_tax_mismatch.png"].status == InvoiceStatus.REVIEW_REQUIRED
    assert by_name["05_cess_and_missing_buyer_gstin.pdf"].validation_status == ValidationStatus.WARNINGS

    # Simulate a human correction on one field to verify Excel provenance tracking
    by_name["04_scanned_invalid_gstin_tax_mismatch.png"].corrections["invoice_date"] = FieldCorrection(
        field="invoice_date",
        extracted_value="2026-12-03",
        corrected_value="2026-12-03",
        corrected_by="accounts_exec",
    )

    xlsx_path = tmp_path / "InvoiceIQ_Draft_BATCH-2026-001.xlsx"
    generate_excel_workbook(batch, invoices, xlsx_path, workbook_type="DRAFT")
    assert xlsx_path.exists()

    wb = load_workbook(xlsx_path)
    assert wb.sheetnames == [
        "Invoice Register",
        "Invoice Line Items",
        "GST Summary",
        "Vendor Summary",
        "Exceptions",
        "Processing Metadata",
    ]
    ws_reg = wb["Invoice Register"]
    assert ws_reg.max_row == 7  # 1 header + 5 invoices + 1 TOTAL row
    assert ws_reg["A7"].value == "TOTAL"
    assert str(ws_reg["R7"].value).startswith("=SUM(")

    ws_exc = wb["Exceptions"]
    assert ws_exc.max_row >= 5  # 4 findings from inv 04 + 1 from inv 05


def test_damaged_pdf_fails_gracefully_without_blocking_batch(tmp_path: Path) -> None:
    sample_valid = Path("sample-invoices/01_intra_state_it_services.pdf")
    assert sample_valid.exists()

    batch_dir = tmp_path / "mixed"
    batch_dir.mkdir()
    (batch_dir / "01_valid.pdf").write_bytes(sample_valid.read_bytes())
    (batch_dir / "02_damaged.pdf").write_bytes(b"%PDF-1.4\ncorrupted_bytes_not_a_real_pdf")

    batch, invoices = process_batch_directory(batch_dir, batch_id="BATCH-CORRUPT")
    assert batch.total_files == 2
    assert batch.completed_files == 1
    assert batch.failed_files == 1
    assert batch.status.value == "PARTIALLY_FAILED"

    by_name = {i.source_filename: i for i in invoices}
    assert by_name["01_valid.pdf"].validation_status == ValidationStatus.PASSED
    assert by_name["02_damaged.pdf"].status == InvoiceStatus.FAILED
    assert by_name["02_damaged.pdf"].failure_reason is not None
