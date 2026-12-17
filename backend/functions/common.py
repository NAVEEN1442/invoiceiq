"""Shared Lambda utilities for API Gateway HTTP API (v2) events, Cognito claims, and AWS clients."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

import boto3
from shared.calculations import validate_invoice
from shared.config import get_settings
from shared.enrichment import enrich_invoice_with_groq
from shared.schemas import InvoiceRecord, InvoiceStatus
from shared.storage import DynamoBatchStore


def build_store_from_env() -> DynamoBatchStore:
    cfg = get_settings()
    return DynamoBatchStore(
        batches_table=cfg.batches_table,
        invoices_table=cfg.invoices_table,
        textract_jobs_table=cfg.textract_jobs_table,
        documents_bucket=cfg.documents_bucket,
        region_name=cfg.aws_region,
    )


def get_tenant_id(event: dict[str, Any]) -> str:
    """Extract tenant identifier from Lambda authorizer or Cognito JWT claims, falling back to dev header."""
    req_ctx = event.get("requestContext") or {}
    authorizer = req_ctx.get("authorizer") or {}
    jwt = authorizer.get("jwt") or {}
    lambda_ctx = authorizer.get("lambda") or {}
    claims = jwt.get("claims") or authorizer.get("claims") or lambda_ctx or {}
    tenant = claims.get("custom:tenant_id") or claims.get("sub")
    if tenant:
        return f"TENANT#{tenant}"
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    return headers.get("x-tenant-id") or "TENANT#DEFAULT"


def parse_json_body(event: dict[str, Any]) -> dict[str, Any]:
    raw = event.get("body")
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    return dict(json.loads(raw))


def json_response(status_code: int, payload: Any) -> dict[str, Any]:
    cfg = get_settings()
    headers = {
        "Content-Type": "application/json",
        "Cache-Control": "no-store, no-cache, must-revalidate",
        "Pragma": "no-cache",
        "X-Content-Type-Options": "nosniff",
        "Access-Control-Allow-Origin": cfg.allowed_cors_origin,
    }
    return {
        "statusCode": status_code,
        "headers": headers,
        "body": json.dumps(payload, default=str),
    }


@lru_cache(maxsize=1)
def get_groq_api_key_from_secret(secret_arn: str | None = None) -> str | None:
    """Fetch Groq API key from AWS Secrets Manager once per warm Lambda container."""
    cfg = get_settings()
    arn = secret_arn or cfg.groq_secret_arn
    if not arn:
        return cfg.groq_api_key or None
    client = boto3.client("secretsmanager", region_name=cfg.aws_region)
    resp = client.get_secret_value(SecretId=arn)
    secret_str = resp.get("SecretString") or ""
    if not secret_str:
        return None
    try:
        parsed = json.loads(secret_str)
        val = str(parsed.get("api_key") or parsed.get("GROQ_API_KEY") or "")
        return None if not val or val == "REPLACE_ME" else val
    except json.JSONDecodeError:
        return secret_str


def persist_and_resume_step_functions(
    *,
    record: InvoiceRecord,
    raw_archive: dict[str, Any] | None,
    store: Any,
    sfn: Any,
    task_token: str,
    tenant_id: str,
    batch_id: str,
    invoice_id: str,
) -> InvoiceRecord:
    """Archive raw extraction, validate, optionally enrich, save to DynamoDB, and resume SFN."""
    cfg = get_settings()
    if record.status != InvoiceStatus.FAILED:
        if raw_archive:
            raw_s3_key = f"private/{tenant_id}/{batch_id}/raw-extraction/{invoice_id}.json"
            store.put_json_object(raw_s3_key, raw_archive)
        record = validate_invoice(record)
        if cfg.enable_ai:
            api_key = get_groq_api_key_from_secret()
            record = enrich_invoice_with_groq(record, api_key=api_key)

    store.save_invoice(record)
    store.increment_batch_counters(
        tenant_id,
        batch_id,
        completed_delta=1 if record.status != InvoiceStatus.FAILED else 0,
        failed_delta=1 if record.status == InvoiceStatus.FAILED else 0,
        review_required_delta=1 if record.status == InvoiceStatus.REVIEW_REQUIRED else 0,
    )
    sfn.send_task_success(
        taskToken=task_token,
        output=json.dumps({"invoice_id": invoice_id, "status": record.status.value}),
    )
    return record
