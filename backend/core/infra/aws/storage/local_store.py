"""Local filesystem repository mirroring DynamoDB + S3 layout for offline development."""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path

from domains.schemas import BatchRecord, ExportJobRecord, InvoiceRecord


class LocalBatchStore:
    """Persists batches, invoices, uploaded files, and Excel exports locally."""

    def __init__(self, root_dir: Path = Path("output/store")) -> None:
        self.root_dir = root_dir
        self.batches_dir = root_dir / "batches"
        self.exports_dir = root_dir / "exports"
        self.batches_dir.mkdir(parents=True, exist_ok=True)
        self.exports_dir.mkdir(parents=True, exist_ok=True)

    def _batch_dir(self, batch_id: str) -> Path:
        path = self.batches_dir / batch_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def upload_dir(self, batch_id: str) -> Path:
        path = self._batch_dir(batch_id) / "uploads"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def save_batch(self, batch: BatchRecord) -> BatchRecord:
        bdir = self._batch_dir(batch.batch_id)
        (bdir / "batch.json").write_text(
            batch.model_dump_json(indent=2), encoding="utf-8"
        )
        return batch

    def get_batch(self, batch_id: str, *, tenant_id: str | None = None) -> BatchRecord | None:
        path = self.batches_dir / batch_id / "batch.json"
        if not path.exists():
            return None
        batch = BatchRecord.model_validate_json(path.read_text(encoding="utf-8"))
        if tenant_id and batch.tenant_id != tenant_id:
            return None
        return batch

    def list_batches(self, *, tenant_id: str | None = None) -> list[BatchRecord]:
        batches: list[BatchRecord] = []
        for bfile in sorted(self.batches_dir.glob("*/batch.json")):
            batch = BatchRecord.model_validate_json(bfile.read_text(encoding="utf-8"))
            if tenant_id is None or batch.tenant_id == tenant_id:
                batches.append(batch)
        return batches

    def save_invoices(self, batch_id: str, invoices: Iterable[InvoiceRecord]) -> None:
        bdir = self._batch_dir(batch_id)
        inv_list = [inv.model_dump(mode="json") for inv in invoices]
        (bdir / "invoices.json").write_text(json.dumps(inv_list, indent=2), encoding="utf-8")

    def list_invoices(self, batch_id: str) -> list[InvoiceRecord]:
        path = self.batches_dir / batch_id / "invoices.json"
        if not path.exists():
            return []
        raw = json.loads(path.read_text(encoding="utf-8"))
        return [InvoiceRecord.model_validate(item) for item in raw]

    def get_invoice(self, invoice_id: str, *, batch_id: str | None = None) -> InvoiceRecord | None:
        if batch_id:
            for inv in self.list_invoices(batch_id):
                if inv.invoice_id == invoice_id:
                    return inv
            return None
        for bfile in self.batches_dir.glob("*/invoices.json"):
            raw = json.loads(bfile.read_text(encoding="utf-8"))
            for item in raw:
                if item.get("invoice_id") == invoice_id:
                    return InvoiceRecord.model_validate(item)
        return None

    def save_invoice(self, invoice: InvoiceRecord) -> InvoiceRecord:
        invoices = self.list_invoices(invoice.batch_id)
        updated = False
        for idx, existing in enumerate(invoices):
            if existing.invoice_id == invoice.invoice_id:
                invoices[idx] = invoice
                updated = True
                break
        if not updated:
            invoices.append(invoice)
        self.save_invoices(invoice.batch_id, invoices)
        return invoice

    def save_export(self, export_job: ExportJobRecord) -> ExportJobRecord:
        (self.exports_dir / f"{export_job.export_id}.json").write_text(
            export_job.model_dump_json(indent=2), encoding="utf-8"
        )
        return export_job

    def get_export(self, export_id: str) -> ExportJobRecord | None:
        path = self.exports_dir / f"{export_id}.json"
        if not path.exists():
            return None
        return ExportJobRecord.model_validate_json(path.read_text(encoding="utf-8"))

    def list_exports(self, batch_id: str) -> list[ExportJobRecord]:
        exports: list[ExportJobRecord] = []
        for efile in sorted(self.exports_dir.glob("*.json")):
            job = ExportJobRecord.model_validate_json(efile.read_text(encoding="utf-8"))
            if job.batch_id == batch_id:
                exports.append(job)
        return exports
