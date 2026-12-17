"""API Gateway HTTP API (v2) event parsing, tenant claim extraction, and JSON response helpers."""

from __future__ import annotations

import json
from typing import Any

from infra.config import get_settings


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
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "Access-Control-Allow-Origin": cfg.allowed_cors_origin,
        },
        "body": json.dumps(payload, default=str),
    }
