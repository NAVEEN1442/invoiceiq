"""Benchmark a 50-invoice batch locally and report accuracy, review rate, latency, and AWS cost."""

from __future__ import annotations

import shutil
import sys
import tempfile
import time
from decimal import Decimal
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "backend" / "core"))
sys.path.insert(0, str(_ROOT / "backend"))
sys.path.insert(0, str(_ROOT))

from domains.exports import generate_excel_workbook  # noqa: E402
from domains.schemas import InvoiceStatus  # noqa: E402
from infra.ocr import process_batch_directory  # noqa: E402

from scripts.estimate_batch_cost import estimate_batch_cost  # noqa: E402


def run_benchmark(batch_size: int = 50) -> None:
    sample_dir = Path("sample-invoices")
    source_files = sorted(
        p for p in sample_dir.iterdir()
        if p.is_file() and p.suffix.lower() in {".pdf", ".png", ".jpg", ".jpeg"}
    )
    if not source_files:
        raise RuntimeError("Run scripts/generate_sample_invoices.py first")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        input_dir = tmp_path / "batch50"
        input_dir.mkdir()

        for idx in range(batch_size):
            src = source_files[idx % len(source_files)]
            dst = input_dir / f"{idx + 1:02d}_{src.name}"
            shutil.copy2(src, dst)
            companion = Path(f"{src}.textract.json")
            if companion.exists():
                shutil.copy2(companion, Path(f"{dst}.textract.json"))

        t0 = time.perf_counter()
        batch, invoices = process_batch_directory(
            input_dir,
            batch_id="BENCH-50",
            batch_name="50-Invoice Scale Benchmark",
            enable_ai=True,
        )
        xlsx_path = tmp_path / "InvoiceIQ_Draft_BENCH-50.xlsx"
        generate_excel_workbook(batch, invoices, xlsx_path, workbook_type="DRAFT")
        elapsed = time.perf_counter() - t0

        total_pages = sum(inv.page_count for inv in invoices)
        avg_pages = Decimal(total_pages) / Decimal(batch.total_files)
        cost = estimate_batch_cost(batch.total_files, avg_pages)

        gstin_extracted = sum(1 for inv in invoices if inv.vendor.gstin)
        inv_no_extracted = sum(1 for inv in invoices if inv.invoice_number)
        totals_extracted = sum(1 for inv in invoices if inv.tax.grand_total > 0)
        line_items_total = sum(len(inv.line_items) for inv in invoices)
        review_pct = (batch.review_required / batch.total_files) * 100.0

        print(f"Benchmark Batch       : {batch.total_files} invoices ({total_pages} pages)")
        print(f"Batch Status          : {batch.status.value}")
        print(f"Succeeded / Failed    : {batch.completed_files} / {batch.failed_files}")
        print(f"GSTIN Extracted       : {gstin_extracted}/{batch.total_files} ({gstin_extracted / batch.total_files:.0%})")
        print(f"Invoice No Extracted  : {inv_no_extracted}/{batch.total_files} ({inv_no_extracted / batch.total_files:.0%})")
        print(f"Grand Total Extracted : {totals_extracted}/{batch.total_files} ({totals_extracted / batch.total_files:.0%})")
        print(f"Line Items Extracted  : {line_items_total}")
        print(f"Review Required Rate  : {batch.review_required}/{batch.total_files} ({review_pct:.1f}%)")
        print(f"Local Elapsed Time    : {elapsed:.2f}s ({(elapsed / batch.total_files) * 1000:.1f} ms/invoice)")
        print(f"Draft Workbook Size   : {xlsx_path.stat().st_size / 1024:.1f} KB")
        print(f"Estimated AWS Cost    : ${cost['total_batch_usd']} (${(cost['total_batch_usd'] / Decimal(batch.total_files)):.4f}/invoice)")

        assert batch.total_files == batch_size
        assert all(inv.status != InvoiceStatus.FAILED for inv in invoices)


if __name__ == "__main__":
    run_benchmark(50)
