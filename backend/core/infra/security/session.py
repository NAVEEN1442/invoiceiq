"""Enterprise BFF session security utilities shared across Auth BFF and HTTP API Authorizer."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from functools import lru_cache
from typing import Any

import boto3
from botocore.exceptions import ClientError

SESSION_COOKIE_SECURE_NAME = "__Host-invoiceiq_sid"
SESSION_COOKIE_DEV_NAME = "invoiceiq_sid"
CSRF_COOKIE_SECURE_NAME = "__Host-invoiceiq_csrf"
CSRF_COOKIE_DEV_NAME = "invoiceiq_csrf"

DEFAULT_SESSION_TTL_SECONDS = 7 * 24 * 3600
DEFAULT_IDLE_TIMEOUT_SECONDS = 8 * 3600
CHALLENGE_TTL_SECONDS = 300
TOKEN_REFRESH_SKEW_SECONDS = 60
IDLE_TOUCH_INTERVAL_SECONDS = 60
SAFE_HTTP_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def hash_session_id(raw_sid: str) -> str:
    """Hash opaque session/challenge IDs with SHA-256 before storing or querying DynamoDB."""
    return hashlib.sha256(raw_sid.encode()).hexdigest()


def generate_session_secrets() -> tuple[str, str, str]:
    """Return (raw_sid, hashed_session_id, csrf_token) using 256-bit CSPRNG entropy."""
    raw_sid = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    return raw_sid, hash_session_id(raw_sid), csrf_token


def lower_headers(event: dict[str, Any]) -> dict[str, str]:
    return {str(k).lower(): str(v) for k, v in (event.get("headers") or {}).items()}


def parse_cookies(event: dict[str, Any]) -> dict[str, str]:
    """Extract cookies from API Gateway HTTP API v2 `cookies` array and `Cookie` header."""
    jar: dict[str, str] = {}
    for entry in event.get("cookies") or []:
        if isinstance(entry, str) and "=" in entry:
            name, val = entry.split("=", 1)
            jar[name.strip()] = val.strip()

    raw_header = lower_headers(event).get("cookie", "")
    if raw_header:
        for part in raw_header.split(";"):
            if "=" in part:
                name, val = part.split("=", 1)
                jar.setdefault(name.strip(), val.strip())
    return jar


def extract_session_cookie(event: dict[str, Any]) -> str | None:
    """Return opaque session ID from __Host-invoiceiq_sid or dev fallback cookie."""
    jar = parse_cookies(event)
    return jar.get(SESSION_COOKIE_SECURE_NAME) or jar.get(SESSION_COOKIE_DEV_NAME) or None


def is_https_request(event: dict[str, Any]) -> bool:
    """Determine if cookies must carry `__Host-` and `Secure` attributes."""
    headers = lower_headers(event)
    proto = headers.get("x-forwarded-proto") or headers.get("cloudfront-forwarded-proto") or ""
    if proto.lower() == "https":
        return True
    if proto.lower() == "http":
        return False
    return os.getenv("ENVIRONMENT", "dev").lower() != "local"


def build_session_cookies(
    raw_sid: str,
    csrf_token: str,
    *,
    max_age: int,
    secure: bool = True,
) -> list[str]:
    """Format HttpOnly session cookie + JS-readable CSRF cookie."""
    sid_name = SESSION_COOKIE_SECURE_NAME if secure else SESSION_COOKIE_DEV_NAME
    csrf_name = CSRF_COOKIE_SECURE_NAME if secure else CSRF_COOKIE_DEV_NAME
    sec_flag = " Secure;" if secure else ""
    return [
        f"{sid_name}={raw_sid}; HttpOnly;{sec_flag} SameSite=Lax; Path=/; Max-Age={max_age}",
        f"{csrf_name}={csrf_token};{sec_flag} SameSite=Lax; Path=/; Max-Age={max_age}",
    ]


def build_clear_cookies(*, secure: bool = True) -> list[str]:
    """Expire both session and CSRF cookies across secure and dev names."""
    cookies = [
        f"{SESSION_COOKIE_DEV_NAME}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0; Expires=Thu, 01 Jan 1970 00:00:00 GMT",
        f"{CSRF_COOKIE_DEV_NAME}=; SameSite=Lax; Path=/; Max-Age=0; Expires=Thu, 01 Jan 1970 00:00:00 GMT",
    ]
    if secure:
        cookies.extend(
            [
                f"{SESSION_COOKIE_SECURE_NAME}=; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=0; Expires=Thu, 01 Jan 1970 00:00:00 GMT",
                f"{CSRF_COOKIE_SECURE_NAME}=; Secure; SameSite=Lax; Path=/; Max-Age=0; Expires=Thu, 01 Jan 1970 00:00:00 GMT",
            ]
        )
    return cookies


def decode_jwt_payload(token: str) -> dict[str, Any]:
    """Decode JWT payload received directly over TLS from Cognito."""
    try:
        parts = token.split(".")
        if len(parts) < 2:
            return {}
        payload_b64 = parts[1]
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
        data = json.loads(decoded.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def compute_secret_hash(username: str, client_id: str, client_secret: str) -> str:
    """Compute Cognito HMAC-SHA256 SECRET_HASH for confidential app clients."""
    digest = hmac.new(
        client_secret.encode(),
        f"{username}{client_id}".encode(),
        hashlib.sha256,
    ).digest()
    return base64.b64encode(digest).decode("utf-8")


@lru_cache(maxsize=4)
def _fetch_cognito_client_secret(region: str, user_pool_id: str, client_id: str) -> str:
    """Fetch and cache the confidential Cognito client secret inside warm Lambda containers."""
    client = boto3.client("cognito-idp", region_name=region)
    resp = client.describe_user_pool_client(UserPoolId=user_pool_id, ClientId=client_id)
    return str((resp.get("UserPoolClient") or {}).get("ClientSecret") or "")


def get_cognito_client_secret(
    *,
    region: str | None = None,
    user_pool_id: str | None = None,
    client_id: str | None = None,
    explicit_secret: str | None = None,
) -> str:
    """Resolve client secret from explicit override/env or Cognito DescribeUserPoolClient."""
    secret = explicit_secret if explicit_secret is not None else os.getenv("COGNITO_CLIENT_SECRET", "")
    if secret:
        return secret
    pool_id = user_pool_id or os.getenv("COGNITO_USER_POOL_ID", "")
    cid = client_id or os.getenv("COGNITO_CLIENT_ID", "")
    aws_region = region or os.getenv("AWS_REGION", "us-east-1")
    if not pool_id or not cid:
        return ""
    return _fetch_cognito_client_secret(aws_region, pool_id, cid)


def get_sessions_table() -> Any:
    table_name = os.getenv("SESSIONS_TABLE", "")
    region = os.getenv("AWS_REGION", "us-east-1")
    return boto3.resource("dynamodb", region_name=region).Table(table_name)


def get_cognito_idp_client() -> Any:
    return boto3.client("cognito-idp", region_name=os.getenv("AWS_REGION", "us-east-1"))


def get_session_ttls() -> tuple[int, int]:
    abs_ttl = int(os.getenv("SESSION_TTL_SECONDS", str(DEFAULT_SESSION_TTL_SECONDS)))
    idle_ttl = int(os.getenv("SESSION_IDLE_TIMEOUT_SECONDS", str(DEFAULT_IDLE_TIMEOUT_SECONDS)))
    return abs_ttl, min(idle_ttl, abs_ttl)


def verify_csrf(session: dict[str, Any], event: dict[str, Any], method: str) -> bool:
    """Enforce constant-time X-CSRF-Token verification on mutating HTTP requests."""
    if method.upper() in SAFE_HTTP_METHODS:
        return True
    expected = str(session.get("csrf_token") or "")
    if not expected:
        return False
    provided = lower_headers(event).get("x-csrf-token", "")
    if not provided:
        return False
    return hmac.compare_digest(provided, expected)


def refresh_session_tokens(
    *,
    session: dict[str, Any],
    sessions_table: Any,
    cognito_client: Any,
    client_id: str,
    client_secret: str = "",
    now: int | None = None,
) -> dict[str, Any] | None:
    """Silently refresh Cognito tokens server-side and persist rotated values in DynamoDB."""
    current = int(now if now is not None else time.time())
    refresh_token = str(session.get("refresh_token") or "")
    if not refresh_token:
        return None

    username_for_hash = str(session.get("sub") or session.get("email") or "")
    auth_params: dict[str, str] = {"REFRESH_TOKEN": refresh_token}
    if client_secret and username_for_hash:
        auth_params["SECRET_HASH"] = compute_secret_hash(username_for_hash, client_id, client_secret)

    try:
        resp = cognito_client.initiate_auth(
            ClientId=client_id,
            AuthFlow="REFRESH_TOKEN_AUTH",
            AuthParameters=auth_params,
        )
    except ClientError:
        return None

    result = resp.get("AuthenticationResult") or {}
    new_id_token = str(result.get("IdToken") or "")
    if not new_id_token:
        return None

    new_access_token = str(result.get("AccessToken") or session.get("access_token") or "")
    new_refresh_token = str(result.get("RefreshToken") or refresh_token)
    claims = decode_jwt_payload(new_id_token)
    new_exp = int(claims.get("exp") or (current + 3600))
    _, idle_ttl = get_session_ttls()
    hard_exp = int(session.get("expires_at") or (current + DEFAULT_SESSION_TTL_SECONDS))
    new_idle = min(hard_exp, current + idle_ttl)

    sessions_table.update_item(
        Key={"session_id": session["session_id"]},
        UpdateExpression=(
            "SET id_token = :id, access_token = :acc, refresh_token = :ref, "
            "token_expires_at = :texp, last_seen_at = :now, idle_expires_at = :idle"
        ),
        ExpressionAttributeValues={
            ":id": new_id_token,
            ":acc": new_access_token,
            ":ref": new_refresh_token,
            ":texp": new_exp,
            ":now": current,
            ":idle": new_idle,
        },
    )

    updated = dict(session)
    updated.update(
        {
            "id_token": new_id_token,
            "access_token": new_access_token,
            "refresh_token": new_refresh_token,
            "token_expires_at": new_exp,
            "last_seen_at": current,
            "idle_expires_at": new_idle,
        }
    )
    return updated
