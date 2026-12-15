"""FastAPI application implementing InvoiceIQ /api/v1 Batch, Processing, Review, and Export APIs."""

from __future__ import annotations

import mimetypes
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from shared.calculations import detect_duplicates, summarize_exceptions
from shared.export import generate_excel_workbook
from shared.extraction.pipeline import MAX_BATCH_SIZE, SUPPORTED_EXTENSIONS, process_invoice_file
from shared.review import (
    InvalidCorrectionFieldError,
    VersionConflictError,
    apply_invoice_corrections,
    approve_invoice,
    complete_batch_review,
    reject_invoice,
)
from shared.schemas import (
    BatchRecord,
    BatchStatus,
    ExceptionSummary,
    ExportJobRecord,
    InvoiceRecord,
    InvoiceStatus,
)
from shared.storage import LocalBatchStore


class CreateBatchRequest(BaseModel):
    batch_name: str
    expected_files: int = Field(ge=1, le=MAX_BATCH_SIZE)
    batch_id: str | None = None


class CompleteBatchRequest(BaseModel):
    enable_ai: bool = False
    provider: str | None = None


class PatchInvoiceRequest(BaseModel):
    version: int = Field(ge=1)
    updates: dict[str, Any]
    corrected_by: str = "accounts_exec"
    reason: str | None = None


class ApproveRejectRequest(BaseModel):
    version: int | None = None
    reason: str = "Needs verification"


def create_app(store_dir: Path = Path("output/store")) -> FastAPI:
    """Create a FastAPI app backed by LocalBatchStore (swappable with DynamoDB/S3 in M3)."""
    app = FastAPI(title="InvoiceIQ API", version="0.2.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000", "*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    store = LocalBatchStore(root_dir=store_dir)

    def _tenant(x_tenant_id: str | None) -> str:
        return x_tenant_id or "TENANT#LOCAL"

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "invoiceiq"}

    @app.post("/api/v1/batches", status_code=201)
    def create_batch(
        body: CreateBatchRequest,
        x_tenant_id: str | None = Header(default=None),
    ) -> BatchRecord:
        batch_id = body.batch_id or f"BATCH-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        if store.get_batch(batch_id) is not None:
            raise HTTPException(status_code=409, detail=f"Batch '{batch_id}' already exists")
        now = datetime.now(timezone.utc)
        batch = BatchRecord(
            tenant_id=_tenant(x_tenant_id),
            batch_id=batch_id,
            batch_name=body.batch_name,
            total_files=body.expected_files,
            status=BatchStatus.UPLOADING,
            created_at=now,
            updated_at=now,
        )
        return store.save_batch(batch)

    @app.get("/api/v1/batches")
    def list_batches(x_tenant_id: str | None = Header(default=None)) -> list[BatchRecord]:
        return store.list_batches(tenant_id=_tenant(x_tenant_id))

    @app.get("/api/v1/batches/{batch_id}")
    def get_batch(batch_id: str, x_tenant_id: str | None = Header(default=None)) -> dict[str, Any]:
        batch = store.get_batch(batch_id, tenant_id=_tenant(x_tenant_id))
        if not batch:
            raise HTTPException(status_code=404, detail="Batch not found")
        invoices = store.list_invoices(batch_id)
        summary: ExceptionSummary = summarize_exceptions(invoices)
        return {"batch": batch, "exception_summary": summary}

    @app.post("/api/v1/batches/{batch_id}/uploads")
    async def upload_invoices(
        batch_id: str,
        files: list[UploadFile] = File(...),
        x_tenant_id: str | None = Header(default=None),
    ) -> dict[str, Any]:
        batch = store.get_batch(batch_id, tenant_id=_tenant(x_tenant_id))
        if not batch:
            raise HTTPException(status_code=404, detail="Batch not found")

        upload_dir = store.upload_dir(batch_id)
        existing = [p for p in upload_dir.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS]
        if len(existing) + len(files) > MAX_BATCH_SIZE:
            raise HTTPException(status_code=400, detail=f"Batch limit is {MAX_BATCH_SIZE} files")

        uploaded: list[dict[str, str]] = []
        for idx, file in enumerate(files, start=len(existing) + 1):
            filename = Path(file.filename or f"invoice_{idx}.pdf").name
            ext = Path(filename).suffix.lower()
            if ext not in SUPPORTED_EXTENSIONS:
                raise HTTPException(status_code=400, detail=f"Unsupported file format: {ext}")
            dest = upload_dir / filename
            dest.write_bytes(await file.read())
            uploaded.append({"invoice_id": f"{batch_id}-INV-{idx:03d}", "filename": filename})

        batch.status = BatchStatus.UPLOADING
        batch.updated_at = datetime.now(timezone.utc)
        store.save_batch(batch)
        return {"batch_id": batch_id, "uploaded": uploaded}

    @app.post("/api/v1/batches/{batch_id}/complete")
    def complete_uploads_and_process(
        batch_id: str,
        body: CompleteBatchRequest | None = None,
        x_tenant_id: str | None = Header(default=None),
    ) -> dict[str, Any]:
        batch = store.get_batch(batch_id, tenant_id=_tenant(x_tenant_id))
        if not batch:
            raise HTTPException(status_code=404, detail="Batch not found")

        opts = body or CompleteBatchRequest()
        upload_dir = store.upload_dir(batch_id)
        files = sorted(p for p in upload_dir.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS)
        if not files:
            raise HTTPException(status_code=400, detail="No uploaded invoice files found in batch")

        invoices: list[InvoiceRecord] = []
        for idx, file_path in enumerate(files, start=1):
            inv_id = f"{batch_id}-INV-{idx:03d}"
            rec = process_invoice_file(
                file_path,
                batch_id=batch_id,
                invoice_id=inv_id,
                provider=opts.provider,
                enable_ai=opts.enable_ai,
            )
            invoices.append(rec)

        detect_duplicates(invoices)
        store.save_invoices(batch_id, invoices)

        completed = sum(1 for inv in invoices if inv.status != InvoiceStatus.FAILED)
        failed = sum(1 for inv in invoices if inv.status == InvoiceStatus.FAILED)
        review_req = sum(1 for inv in invoices if inv.status == InvoiceStatus.REVIEW_REQUIRED)
        batch.total_files = len(files)
        batch.completed_files = completed
        batch.failed_files = failed
        batch.review_required = review_req
        batch.status = BatchStatus.PARTIALLY_FAILED if failed > 0 else BatchStatus.REVIEW_PENDING
        batch.updated_at = datetime.now(timezone.utc)
        store.save_batch(batch)

        return {"batch": batch, "exception_summary": summarize_exceptions(invoices)}

    @app.get("/api/v1/batches/{batch_id}/status")
    def get_batch_status(batch_id: str, x_tenant_id: str | None = Header(default=None)) -> dict[str, Any]:
        batch = store.get_batch(batch_id, tenant_id=_tenant(x_tenant_id))
        if not batch:
            raise HTTPException(status_code=404, detail="Batch not found")
        invoices = store.list_invoices(batch_id)
        return {
            "batch_id": batch.batch_id,
            "status": batch.status,
            "total_files": batch.total_files,
            "completed_files": batch.completed_files,
            "failed_files": batch.failed_files,
            "review_required": batch.review_required,
            "exception_summary": summarize_exceptions(invoices),
        }

    @app.get("/api/v1/batches/{batch_id}/invoices")
    def list_batch_invoices(batch_id: str, x_tenant_id: str | None = Header(default=None)) -> list[InvoiceRecord]:
        batch = store.get_batch(batch_id, tenant_id=_tenant(x_tenant_id))
        if not batch:
            raise HTTPException(status_code=404, detail="Batch not found")
        return store.list_invoices(batch_id)

    @app.get("/api/v1/invoices/{invoice_id}")
    def get_invoice(invoice_id: str, x_tenant_id: str | None = Header(default=None)) -> InvoiceRecord:
        inv = store.get_invoice(invoice_id)
        if not inv:
            raise HTTPException(status_code=404, detail="Invoice not found")
        batch = store.get_batch(inv.batch_id, tenant_id=_tenant(x_tenant_id))
        if not batch:
            raise HTTPException(status_code=404, detail="Invoice not found")
        return inv

    @app.get("/api/v1/invoices/{invoice_id}/source")
    def get_invoice_source(invoice_id: str, x_tenant_id: str | None = Header(default=None)) -> FileResponse:
        inv = store.get_invoice(invoice_id)
        if not inv:
            raise HTTPException(status_code=404, detail="Invoice not found")
        batch = store.get_batch(inv.batch_id, tenant_id=_tenant(x_tenant_id))
        if not batch:
            raise HTTPException(status_code=404, detail="Invoice not found")
        src_path = Path(inv.source_file_key)
        if not src_path.exists():
            raise HTTPException(status_code=404, detail="Original invoice file not found")
        media_type = mimetypes.guess_type(src_path.name)[0] or "application/octet-stream"
        return FileResponse(
            path=src_path,
            media_type=media_type,
            headers={"Content-Disposition": f'inline; filename="{src_path.name}"'},
        )

    @app.patch("/api/v1/invoices/{invoice_id}")
    def patch_invoice(
        invoice_id: str,
        body: PatchInvoiceRequest,
        x_tenant_id: str | None = Header(default=None),
    ) -> InvoiceRecord:
        inv = store.get_invoice(invoice_id)
        if not inv:
            raise HTTPException(status_code=404, detail="Invoice not found")
        batch = store.get_batch(inv.batch_id, tenant_id=_tenant(x_tenant_id))
        if not batch:
            raise HTTPException(status_code=404, detail="Invoice not found")

        all_invoices = store.list_invoices(inv.batch_id)
        try:
            updated = apply_invoice_corrections(
                inv,
                body.updates,
                expected_version=body.version,
                corrected_by=body.corrected_by,
                reason=body.reason,
                batch_invoices=all_invoices,
            )
        except VersionConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (InvalidCorrectionFieldError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        for idx, item in enumerate(all_invoices):
            if item.invoice_id == updated.invoice_id:
                all_invoices[idx] = updated
                break
        store.save_invoices(inv.batch_id, all_invoices)

        batch.review_required = sum(1 for i in all_invoices if i.status == InvoiceStatus.REVIEW_REQUIRED)
        if batch.status == BatchStatus.REVIEW_PENDING:
            batch.status = BatchStatus.REVIEW_IN_PROGRESS
        batch.updated_at = datetime.now(timezone.utc)
        store.save_batch(batch)
        return updated

    @app.post("/api/v1/invoices/{invoice_id}/approve")
    def approve_invoice_endpoint(
        invoice_id: str,
        body: ApproveRejectRequest | None = None,
        x_tenant_id: str | None = Header(default=None),
    ) -> InvoiceRecord:
        inv = store.get_invoice(invoice_id)
        if not inv:
            raise HTTPException(status_code=404, detail="Invoice not found")
        batch = store.get_batch(inv.batch_id, tenant_id=_tenant(x_tenant_id))
        if not batch:
            raise HTTPException(status_code=404, detail="Invoice not found")
        try:
            updated = approve_invoice(inv, expected_version=body.version if body else None)
        except VersionConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        store.save_invoice(updated)
        all_invoices = store.list_invoices(inv.batch_id)
        batch.review_required = sum(1 for i in all_invoices if i.status == InvoiceStatus.REVIEW_REQUIRED)
        batch.status = BatchStatus.REVIEW_IN_PROGRESS
        batch.updated_at = datetime.now(timezone.utc)
        store.save_batch(batch)
        return updated

    @app.post("/api/v1/invoices/{invoice_id}/reject")
    def reject_invoice_endpoint(
        invoice_id: str,
        body: ApproveRejectRequest,
        x_tenant_id: str | None = Header(default=None),
    ) -> InvoiceRecord:
        inv = store.get_invoice(invoice_id)
        if not inv:
            raise HTTPException(status_code=404, detail="Invoice not found")
        batch = store.get_batch(inv.batch_id, tenant_id=_tenant(x_tenant_id))
        if not batch:
            raise HTTPException(status_code=404, detail="Invoice not found")
        try:
            updated = reject_invoice(inv, reason=body.reason, expected_version=body.version)
        except VersionConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        store.save_invoice(updated)
        all_invoices = store.list_invoices(inv.batch_id)
        batch.review_required = sum(1 for i in all_invoices if i.status == InvoiceStatus.REVIEW_REQUIRED)
        batch.status = BatchStatus.REVIEW_IN_PROGRESS
        batch.updated_at = datetime.now(timezone.utc)
        store.save_batch(batch)
        return updated

    @app.post("/api/v1/batches/{batch_id}/review/complete")
    def complete_review_endpoint(
        batch_id: str,
        x_tenant_id: str | None = Header(default=None),
    ) -> BatchRecord:
        batch = store.get_batch(batch_id, tenant_id=_tenant(x_tenant_id))
        if not batch:
            raise HTTPException(status_code=404, detail="Batch not found")
        invoices = store.list_invoices(batch_id)
        updated_batch = complete_batch_review(batch, invoices)
        store.save_invoices(batch_id, invoices)
        return store.save_batch(updated_batch)

    def _create_export(batch_id: str, export_type: str, tenant_id: str) -> ExportJobRecord:
        batch = store.get_batch(batch_id, tenant_id=tenant_id)
        if not batch:
            raise HTTPException(status_code=404, detail="Batch not found")
        invoices = store.list_invoices(batch_id)
        if not invoices:
            raise HTTPException(status_code=400, detail="Batch has no processed invoices to export")

        export_id = f"EXP-{uuid.uuid4().hex[:8].upper()}"
        prefix = "Draft" if export_type == "DRAFT" else "Final"
        filename = f"InvoiceIQ_{prefix}_{batch_id}.xlsx"
        out_path = store.exports_dir / f"{export_id}_{filename}"
        generate_excel_workbook(batch, invoices, out_path, workbook_type=export_type)

        if export_type == "FINAL":
            batch.status = BatchStatus.COMPLETED
            batch.updated_at = datetime.now(timezone.utc)
            store.save_batch(batch)

        job = ExportJobRecord(
            export_id=export_id,
            batch_id=batch_id,
            export_type=export_type,
            filename=filename,
            file_path=str(out_path),
        )
        return store.save_export(job)

    @app.post("/api/v1/batches/{batch_id}/exports", status_code=202)
    def export_draft_excel(batch_id: str, x_tenant_id: str | None = Header(default=None)) -> ExportJobRecord:
        return _create_export(batch_id, "DRAFT", _tenant(x_tenant_id))

    @app.post("/api/v1/batches/{batch_id}/exports/final", status_code=202)
    def export_final_excel(batch_id: str, x_tenant_id: str | None = Header(default=None)) -> ExportJobRecord:
        return _create_export(batch_id, "FINAL", _tenant(x_tenant_id))

    @app.get("/api/v1/batches/{batch_id}/exports")
    def list_batch_exports(batch_id: str, x_tenant_id: str | None = Header(default=None)) -> list[ExportJobRecord]:
        batch = store.get_batch(batch_id, tenant_id=_tenant(x_tenant_id))
        if not batch:
            raise HTTPException(status_code=404, detail="Batch not found")
        return store.list_exports(batch_id)

    @app.get("/api/v1/exports/{export_id}/download")
    def download_export(export_id: str, x_tenant_id: str | None = Header(default=None)) -> FileResponse:
        job = store.get_export(export_id)
        if not job:
            raise HTTPException(status_code=404, detail="Export job not found")
        batch = store.get_batch(job.batch_id, tenant_id=_tenant(x_tenant_id))
        if not batch:
            raise HTTPException(status_code=404, detail="Export job not found")
        file_path = Path(job.file_path)
        if not file_path.exists():
            raise HTTPException(status_code=404, detail="Export file not found on disk")
        return FileResponse(
            path=file_path,
            filename=job.filename,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    return app


app = create_app()
