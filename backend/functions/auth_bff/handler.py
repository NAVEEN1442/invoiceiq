"""Lambda handler for Enterprise BFF Authentication (/auth/login, /auth/new-password, /auth/me, /auth/logout)."""

from __future__ import annotations

import json
import logging
import os
import secrets
import time
from typing import Any

from botocore.exceptions import ClientError
from functions.common import parse_json_body
from functions.session_security import (
    CHALLENGE_TTL_SECONDS,
    TOKEN_REFRESH_SKEW_SECONDS,
    build_clear_cookies,
    build_session_cookies,
    compute_secret_hash,
    decode_jwt_payload,
    extract_session_cookie,
    generate_session_secrets,
    get_cognito_client_secret,
    get_cognito_idp_client,
    get_session_ttls,
    get_sessions_table,
    hash_session_id,
    is_https_request,
    lower_headers,
    refresh_session_tokens,
    verify_csrf,
)

logger = logging.getLogger(__name__)


def _auth_response(
    status_code: int,
    payload: Any,
    *,
    cookies: list[str] | None = None,
) -> dict[str, Any]:
    resp: dict[str, Any] = {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
        },
        "body": json.dumps(payload, default=str),
    }
    if cookies:
        resp["cookies"] = cookies
    return resp


def _create_authenticated_session(
    *,
    auth_result: dict[str, Any],
    fallback_email: str,
    event: dict[str, Any],
    sessions_table: Any,
    now: int,
) -> dict[str, Any]:
    id_token = str(auth_result.get("IdToken") or "")
    access_token = str(auth_result.get("AccessToken") or "")
    refresh_token = str(auth_result.get("RefreshToken") or "")
    if not id_token or not refresh_token:
        return _auth_response(502, {"error": "Incomplete token set returned by identity provider."})

    # Invalidate any pre-existing session cookie to prevent session fixation
    old_sid = extract_session_cookie(event)
    if old_sid:
        sessions_table.delete_item(Key={"session_id": hash_session_id(old_sid)})

    claims = decode_jwt_payload(id_token)
    sub = str(claims.get("sub") or fallback_email)
    email = str(claims.get("email") or fallback_email)
    tenant_id = str(claims.get("custom:tenant_id") or sub)
    token_exp = int(claims.get("exp") or (now + 3600))

    abs_ttl, idle_ttl = get_session_ttls()
    raw_sid, session_hash, csrf_token = generate_session_secrets()
    expires_at = now + abs_ttl
    idle_expires_at = now + idle_ttl

    sessions_table.put_item(
        Item={
            "session_id": session_hash,
            "record_type": "SESSION",
            "sub": sub,
            "email": email,
            "tenant_id": tenant_id,
            "id_token": id_token,
            "access_token": access_token,
            "refresh_token": refresh_token,
            "csrf_token": csrf_token,
            "token_expires_at": token_exp,
            "created_at": now,
            "last_seen_at": now,
            "idle_expires_at": idle_expires_at,
            "expires_at": expires_at,
            "ttl": expires_at,
        }
    )

    secure = is_https_request(event)
    cookies = build_session_cookies(raw_sid, csrf_token, max_age=abs_ttl, secure=secure)
    return _auth_response(
        200,
        {
            "status": "SUCCESS",
            "signed_in": True,
            "email": email,
            "tenant_id": tenant_id,
            "csrf_token": csrf_token,
        },
        cookies=cookies,
    )


def _map_cognito_error(err: ClientError) -> dict[str, Any]:
    code = str(err.response.get("Error", {}).get("Code") or "")
    msg = str(err.response.get("Error", {}).get("Message") or "")
    if code in ("NotAuthorizedException", "UserNotFoundException"):
        return _auth_response(401, {"error": "Incorrect email or password."})
    if code == "UserNotConfirmedException":
        return _auth_response(403, {"error": "This account has not been confirmed yet."})
    if code == "PasswordResetRequiredException":
        return _auth_response(403, {"error": "A password reset is required for this account."})
    if code == "InvalidPasswordException":
        return _auth_response(400, {"error": msg or "Password does not meet Cognito policy requirements."})
    if code in ("TooManyRequestsException", "LimitExceededException"):
        return _auth_response(429, {"error": "Too many attempts. Please wait a moment and try again."})
    return _auth_response(400, {"error": msg or "Authentication failed."})


def lambda_handler(
    event: dict[str, Any],
    context: Any = None,
    *,
    sessions_table: Any | None = None,
    cognito_client: Any | None = None,
    client_secret: str | None = None,
    now_fn: Any = time.time,
) -> dict[str, Any]:
    req_ctx = event.get("requestContext") or {}
    http = req_ctx.get("http") or {}
    method = (http.get("method") or event.get("httpMethod") or "GET").upper()
    path = http.get("path") or event.get("rawPath") or event.get("path") or ""
    now = int(now_fn())

    sessions_table = sessions_table or get_sessions_table()
    cognito_client = cognito_client or get_cognito_idp_client()
    client_id = os.getenv("COGNITO_CLIENT_ID", "")
    resolved_secret = get_cognito_client_secret(explicit_secret=client_secret)

    # POST /auth/login
    if method == "POST" and path.endswith("/auth/login"):
        body = parse_json_body(event)
        email = str(body.get("email") or "").strip()
        password = str(body.get("password") or "")
        if not email or not password:
            return _auth_response(400, {"error": "Email and password are required."})
        if not client_id:
            return _auth_response(500, {"error": "Server authentication client is not configured."})

        auth_params: dict[str, str] = {"USERNAME": email, "PASSWORD": password}
        if resolved_secret:
            auth_params["SECRET_HASH"] = compute_secret_hash(email, client_id, resolved_secret)

        try:
            resp = cognito_client.initiate_auth(
                ClientId=client_id,
                AuthFlow="USER_PASSWORD_AUTH",
                AuthParameters=auth_params,
            )
        except ClientError as exc:
            logger.warning("Auth login rejected for %s: %s", email, exc.response.get("Error", {}).get("Code"))
            return _map_cognito_error(exc)

        challenge = resp.get("ChallengeName")
        if challenge == "NEW_PASSWORD_REQUIRED":
            challenge_token = secrets.token_urlsafe(32)
            sessions_table.put_item(
                Item={
                    "session_id": hash_session_id(challenge_token),
                    "record_type": "CHALLENGE",
                    "email": email,
                    "cognito_session": str(resp.get("Session") or ""),
                    "expires_at": now + CHALLENGE_TTL_SECONDS,
                    "ttl": now + CHALLENGE_TTL_SECONDS,
                }
            )
            return _auth_response(
                200,
                {
                    "status": "NEW_PASSWORD_REQUIRED",
                    "email": email,
                    "challenge_id": challenge_token,
                },
            )

        if challenge:
            return _auth_response(400, {"error": f"Unsupported Cognito challenge: {challenge}"})

        auth_result = resp.get("AuthenticationResult") or {}
        return _create_authenticated_session(
            auth_result=auth_result,
            fallback_email=email,
            event=event,
            sessions_table=sessions_table,
            now=now,
        )

    # POST /auth/new-password
    if method == "POST" and path.endswith("/auth/new-password"):
        body = parse_json_body(event)
        challenge_id = str(body.get("challenge_id") or "").strip()
        new_password = str(body.get("new_password") or "")
        if not challenge_id or len(new_password) < 8:
            return _auth_response(400, {"error": "Valid challenge_id and password (min 8 chars) are required."})

        challenge_key = {"session_id": hash_session_id(challenge_id)}
        item = (sessions_table.get_item(Key=challenge_key) or {}).get("Item")
        if (
            not item
            or item.get("record_type") != "CHALLENGE"
            or now >= int(item.get("expires_at") or 0)
        ):
            return _auth_response(401, {"error": "Password change challenge expired. Please sign in again."})

        email = str(item.get("email") or "")
        responses: dict[str, str] = {"USERNAME": email, "NEW_PASSWORD": new_password}
        if resolved_secret:
            responses["SECRET_HASH"] = compute_secret_hash(email, client_id, resolved_secret)

        try:
            resp = cognito_client.respond_to_auth_challenge(
                ClientId=client_id,
                ChallengeName="NEW_PASSWORD_REQUIRED",
                Session=str(item.get("cognito_session") or ""),
                ChallengeResponses=responses,
            )
        except ClientError as exc:
            return _map_cognito_error(exc)

        # Single-use challenge: remove after successful password update
        sessions_table.delete_item(Key=challenge_key)
        auth_result = resp.get("AuthenticationResult") or {}
        return _create_authenticated_session(
            auth_result=auth_result,
            fallback_email=email,
            event=event,
            sessions_table=sessions_table,
            now=now,
        )

    # GET /auth/me
    if method == "GET" and path.endswith("/auth/me"):
        secure = is_https_request(event)
        raw_sid = extract_session_cookie(event)
        if not raw_sid:
            return _auth_response(200, {"signed_in": False, "email": None})

        session_hash = hash_session_id(raw_sid)
        session = (sessions_table.get_item(Key={"session_id": session_hash}) or {}).get("Item")
        if not session or session.get("record_type") != "SESSION":
            return _auth_response(
                200,
                {"signed_in": False, "email": None},
                cookies=build_clear_cookies(secure=secure),
            )

        hard_exp = int(session.get("expires_at") or 0)
        idle_exp = int(session.get("idle_expires_at") or 0)
        if now >= hard_exp or now >= idle_exp:
            sessions_table.delete_item(Key={"session_id": session_hash})
            return _auth_response(
                200,
                {"signed_in": False, "email": None},
                cookies=build_clear_cookies(secure=secure),
            )

        token_exp = int(session.get("token_expires_at") or 0)
        if now >= token_exp - TOKEN_REFRESH_SKEW_SECONDS:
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
                return _auth_response(
                    200,
                    {"signed_in": False, "email": None},
                    cookies=build_clear_cookies(secure=secure),
                )
            session = refreshed

        return _auth_response(
            200,
            {
                "signed_in": True,
                "email": session.get("email"),
                "tenant_id": session.get("tenant_id"),
                "csrf_token": session.get("csrf_token"),
            },
        )

    # POST /auth/logout
    if method == "POST" and path.endswith("/auth/logout"):
        secure = is_https_request(event)
        raw_sid = extract_session_cookie(event)
        if raw_sid:
            session_hash = hash_session_id(raw_sid)
            session = (sessions_table.get_item(Key={"session_id": session_hash}) or {}).get("Item")
            if session and session.get("record_type") == "SESSION":
                # Require matching CSRF token (or allow if browser sent no CSRF header? Enforce CSRF!)
                if lower_headers(event).get("x-csrf-token") and not verify_csrf(session, event, "POST"):
                    return _auth_response(403, {"error": "Invalid CSRF token."})
                if not verify_csrf(session, event, "POST"):
                    return _auth_response(403, {"error": "Missing CSRF token."})

                refresh_token = str(session.get("refresh_token") or "")
                if refresh_token and client_id:
                    revoke_kwargs: dict[str, str] = {"Token": refresh_token, "ClientId": client_id}
                    if resolved_secret:
                        revoke_kwargs["ClientSecret"] = resolved_secret
                    try:
                        cognito_client.revoke_token(**revoke_kwargs)
                    except ClientError:
                        logger.warning("Cognito RevokeToken failed during logout; continuing local delete.")

                sessions_table.delete_item(Key={"session_id": session_hash})

        return _auth_response(
            200,
            {"signed_in": False, "email": None},
            cookies=build_clear_cookies(secure=secure),
        )

    return _auth_response(404, {"error": "Auth endpoint not found."})
