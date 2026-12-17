"""Local CLI entrypoint for InvoiceIQ Milestone 1 extraction, validation, and Excel export."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parent
_CORE_DIR = _BACKEND_DIR / "core"
for _p in (str(_CORE_DIR), str(_BACKEND_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from domains.calculations import summarize_exceptions  # noqa: E402
from domains.exports import generate_excel_workbook  # noqa: E402
from infra.ocr import process_batch_directory  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="invoiceiq",
        description="InvoiceIQ — Indian GST invoice extraction, validation, and Excel generator",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    proc = sub.add_parser("process", help="Process a directory of GST invoices into JSON + Excel")
    proc.add_argument("--input-dir", type=Path, default=Path("sample-invoices"))
    proc.add_argument("--output-dir", type=Path, default=Path("output"))
    proc.add_argument("--batch-id", type=str, default="BATCH-2026-001")
    proc.add_argument("--batch-name", type=str, default="Sample Indian GST Invoices")
    proc.add_argument(
        "--provider",
        type=str,
        default="auto",
        help="OCR provider or comma-separated fallback chain (auto, local, groq, bedrock, textract, or e.g. groq,bedrock,textract)",
    )
    proc.add_argument("--region", type=str, default="us-east-1")
    proc.add_argument(
        "--enable-ai",
        action="store_true",
        help="Run Stage E AI normalization & expense categorization (Groq if GROQ_API_KEY set, else heuristic fallback)",
    )

    serve = sub.add_parser("serve", help="Run the local FastAPI REST server")
    serve.add_argument("--host", type=str, default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "process":
        batch, invoices = process_batch_directory(
            args.input_dir,
            batch_id=args.batch_id,
            batch_name=args.batch_name,
            provider=args.provider,
            region=args.region,
            enable_ai=args.enable_ai,
        )

        args.output_dir.mkdir(parents=True, exist_ok=True)
        excel_path = args.output_dir / f"InvoiceIQ_Draft_{args.batch_id}.xlsx"
        generate_excel_workbook(batch, invoices, excel_path, workbook_type="DRAFT")

        summary = summarize_exceptions(invoices)
        json_path = args.output_dir / f"{args.batch_id}_results.json"
        payload = {
            "batch": batch.model_dump(mode="json"),
            "exception_summary": summary.model_dump(mode="json"),
            "invoices": [inv.model_dump(mode="json") for inv in invoices],
        }
        json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

        print(f"Batch ID        : {batch.batch_id}")
        print(f"Batch Status    : {batch.status.value}")
        print(f"Total Files     : {batch.total_files}")
        print(f"Completed       : {batch.completed_files}")
        print(f"Failed          : {batch.failed_files}")
        print(f"Review Required : {batch.review_required}")
        print(
            f"Exceptions      : {summary.total_findings} "
            f"(errors={summary.error_count}, warnings={summary.warning_count}, info={summary.info_count})"
        )
        print(f"Draft Workbook  : {excel_path}")
        print(f"Structured JSON : {json_path}")
        print("\nPer-Invoice Summary:")
        for inv in invoices:
            print(
                f"  - {inv.invoice_id} | {inv.source_filename} | "
                f"No={inv.invoice_number or 'N/A'} | Vendor={inv.vendor.name or 'N/A'} | "
                f"Total=INR {inv.tax.grand_total} | Validation={inv.validation_status.value} | "
                f"Status={inv.status.value} | Findings={len(inv.validation_errors)}"
            )
        return 0

    if args.command == "serve":
        import uvicorn

        uvicorn.run("services.local_api.app:app", host=args.host, port=args.port, reload=False)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
