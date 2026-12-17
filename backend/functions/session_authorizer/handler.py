"""HTTP API v2 Lambda Authorizer enforcing HttpOnly session cookies, server-side refresh, and CSRF checks."""

from __future__ import annotations

import os
import time
from typing import Any

from functions.session_security import (
    DEFAULT_SESSION_TTL_SECONDS,
    IDLE_TOUCH_INTERVAL_SECONDS,
    TOKEN_REFRESH_SKEW_SECONDS,
    extract_session_cookie,
    get_cognito_client_secret,
    get_cognito_idp_client,
    get_session_ttls,
    get_sessions_table,
    hash_session_id,
    refresh_session_tokens,
    verify_csrf,
)


def _deny() -> dict[str, Any]:
    return {"isAuthorized": False}


def lambda_handler(
    event: dict[str, Any],
    context: Any = None,
    *,
    sessions_table: Any | None = None,
    cognito_client: Any | None = None,
    client_secret: str | None = None,
    now_fn: Any = time.time,
) -> dict[str, Any]:
    raw_sid = extract_session_cookie(event)
    if not raw_sid:
        return _deny()

    now = int(now_fn())
    sessions_table = sessions_table or get_sessions_table()
    session_hash = hash_session_id(raw_sid)
    session = (sessions_table.get_item(Key={"session_id": session_hash}) or {}).get("Item")

    if not session or session.get("record_type") != "SESSION" or session.get("revoked"):
        return _deny()

    hard_exp = int(session.get("expires_at") or 0)
    idle_exp = int(session.get("idle_expires_at") or 0)
    if now >= hard_exp or now >= idle_exp:
        sessions_table.delete_item(Key={"session_id": session_hash})
        return _deny()

    req_ctx = event.get("requestContext") or {}
    http = req_ctx.get("http") or {}
    method = str(http.get("method") or "GET").upper()

    if not verify_csrf(session, event, method):
        return _deny()

    token_exp = int(session.get("token_expires_at") or 0)
    if now >= token_exp - TOKEN_REFRESH_SKEW_SECONDS:
        cognito_client = cognito_client or get_cognito_idp_client()
        client_id = os.getenv("COGNITO_CLIENT_ID", "")
        resolved_secret = get_cognito_client_secret(explicit_secret=client_secret)
        refreshed = refresh_session_tokens(
            session=session,
            sessions_table=sessions_table,
            cognito_client=cognito_client,
            client_id=client_id,
            client_secret=resolved_secret,
            now=now,
        )
        if not refreshed:
            sessions_table.delete_item(Key={"session_id": session_hash})
            return _deny()
        session = refreshed
    else:
        last_seen = int(session.get("last_seen_at") or 0)
        if now - last_seen >= IDLE_TOUCH_INTERVAL_SECONDS:
            _, idle_ttl = get_session_ttls()
            new_idle = min(hard_exp or (now + DEFAULT_SESSION_TTL_SECONDS), now + idle_ttl)
            sessions_table.update_item(
                Key={"session_id": session_hash},
                UpdateExpression="SET last_seen_at = :now, idle_expires_at = :idle",
                ExpressionAttributeValues={":now": now, ":idle": new_idle},
            )

    return {
        "isAuthorized": True,
        "context": {
            "sub": str(session.get("sub") or ""),
            "email": str(session.get("email") or ""),
            "custom:tenant_id": str(session.get("tenant_id") or session.get("sub") or ""),
            "session_id": session_hash[:12],
        },
    }
