"""AWS Secrets Manager helpers cached per warm Lambda container."""

from __future__ import annotations

import json
from functools import lru_cache

import boto3

from infra.config import get_settings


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
