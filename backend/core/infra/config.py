"""Centralized environment-driven configuration for InvoiceIQ (local & AWS Lambda)."""

from __future__ import annotations

import os
from dataclasses import dataclass

VALID_OCR_PROVIDERS = ("local", "groq", "bedrock", "textract")


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded strictly from environment variables."""

    environment: str
    aws_region: str
    ocr_provider: str  # auto | local | groq | bedrock | textract | comma-separated chain
    ocr_fallback_order: str
    bedrock_model_id: str
    groq_vision_model: str
    batches_table: str
    invoices_table: str
    textract_jobs_table: str
    documents_bucket: str
    state_machine_arn: str
    textract_sns_topic_arn: str
    textract_sns_role_arn: str
    groq_secret_arn: str
    groq_api_key: str
    enable_ai: bool
    max_batch_size: int
    max_file_size_bytes: int
    max_pdf_pages: int
    presigned_url_ttl_seconds: int
    allowed_cors_origin: str


def get_settings() -> Settings:
    """Read configuration from environment variables with zero hardcoded secrets or account IDs."""
    return Settings(
        environment=os.getenv("ENVIRONMENT", "dev"),
        aws_region=os.getenv("AWS_REGION", "us-east-1"),
        ocr_provider=os.getenv("OCR_PROVIDER", "auto").strip().lower(),
        ocr_fallback_order=os.getenv("OCR_FALLBACK_ORDER", "local,textract,bedrock,groq").strip().lower(),
        bedrock_model_id=os.getenv("BEDROCK_MODEL_ID", "us.amazon.nova-lite-v1:0"),
        groq_vision_model=os.getenv("GROQ_VISION_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct"),
        batches_table=os.getenv("BATCHES_TABLE", ""),
        invoices_table=os.getenv("INVOICES_TABLE", ""),
        textract_jobs_table=os.getenv("TEXTRACT_JOBS_TABLE", ""),
        documents_bucket=os.getenv("DOCUMENTS_BUCKET", ""),
        state_machine_arn=os.getenv("STATE_MACHINE_ARN", ""),
        textract_sns_topic_arn=os.getenv("TEXTRACT_SNS_TOPIC_ARN", ""),
        textract_sns_role_arn=os.getenv("TEXTRACT_SNS_ROLE_ARN", ""),
        groq_secret_arn=os.getenv("GROQ_SECRET_ARN", ""),
        groq_api_key=os.getenv("GROQ_API_KEY", ""),
        enable_ai=os.getenv("ENABLE_AI", "false").lower() == "true",
        max_batch_size=int(os.getenv("MAX_BATCH_SIZE", "50")),
        max_file_size_bytes=int(os.getenv("MAX_FILE_SIZE_BYTES", str(15 * 1024 * 1024))),
        max_pdf_pages=int(os.getenv("MAX_PDF_PAGES", "20")),
        presigned_url_ttl_seconds=int(os.getenv("PRESIGNED_URL_TTL_SECONDS", "900")),
        allowed_cors_origin=os.getenv("ALLOWED_CORS_ORIGIN", "*"),
    )


def resolve_ocr_chain(
    provider_override: str | None = None,
    *,
    include_local: bool = True,
) -> list[str]:
    """Resolve ordered list of OCR providers to attempt before failing.

    - `auto` uses `OCR_FALLBACK_ORDER` (e.g. `local,groq,bedrock,textract` or `groq,bedrock,textract`).
    - Comma-separated values (e.g. `groq,bedrock`) use that exact sequence.
    - A single provider name (e.g. `bedrock`) runs only that provider.
    """
    cfg = get_settings()
    raw = (provider_override or cfg.ocr_provider or "auto").strip().lower()

    if raw == "auto":
        candidates = [p.strip() for p in cfg.ocr_fallback_order.split(",") if p.strip()]
    elif "," in raw:
        candidates = [p.strip() for p in raw.split(",") if p.strip()]
    else:
        candidates = [raw]

    chain: list[str] = []
    for p in candidates:
        if p not in VALID_OCR_PROVIDERS:
            raise ValueError(f"Unsupported OCR provider '{p}'; valid: {VALID_OCR_PROVIDERS}")
        if p == "local" and not include_local:
            continue
        if p not in chain:
            chain.append(p)
    return chain
