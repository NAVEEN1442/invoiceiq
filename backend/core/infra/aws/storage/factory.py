"""Environment-driven factory for DynamoBatchStore."""

from __future__ import annotations

from infra.aws.storage.dynamo_store import DynamoBatchStore
from infra.config import get_settings


def build_store_from_env() -> DynamoBatchStore:
    cfg = get_settings()
    return DynamoBatchStore(
        batches_table=cfg.batches_table,
        invoices_table=cfg.invoices_table,
        textract_jobs_table=cfg.textract_jobs_table,
        documents_bucket=cfg.documents_bucket,
        region_name=cfg.aws_region,
    )
