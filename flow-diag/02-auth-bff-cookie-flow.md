# 02 — Enterprise BFF Authentication, HttpOnly Cookies & CSRF Flow

Tokens never enter browser storage (`localStorage` or `sessionStorage`). Cognito ID, Access, and Refresh tokens remain server-side inside DynamoDB `SessionsTable`, while the browser receives only an opaque `HttpOnly; Secure; SameSite=Lax` cookie (`__Host-invoiceiq_sid`) and a CSRF token.

```mermaid
sequenceDiagram
    autonumber
    actor U as Browser (Next.js AppShell)
    participant CF as CloudFront (/auth/* & /api/*)
    participant BFF as AuthBffFunction
    participant AZ as SessionAuthorizerFunction
    participant Cog as Cognito UserPoolBffClient (Secret)
    participant DDB as DynamoDB SessionsTable
    participant API as Batch / Review / Excel Lambdas

    U->>CF: POST /auth/login (email, password over TLS)
    CF->>BFF: Forward request (same origin)
    BFF->>Cog: InitiateAuth (USER_PASSWORD_AUTH + SECRET_HASH)
    alt First-Time Temp Password
        Cog-->>BFF: Challenge: NEW_PASSWORD_REQUIRED
        BFF->>DDB: Save SHA-256(challenge_id) + TTL 300s
        BFF-->>U: 200 {status: NEW_PASSWORD_REQUIRED, challenge_id}
        U->>CF: POST /auth/new-password (challenge_id, new_password)
        BFF->>DDB: Consume & delete single-use challenge record
        BFF->>Cog: RespondToAuthChallenge (SECRET_HASH)
    end
    Cog-->>BFF: IdToken + AccessToken + RefreshToken
    BFF->>DDB: Delete any prior sid; Put SHA-256(raw_sid), tokens, csrf_token, idle & hard TTL
    BFF-->>U: Set-Cookie: __Host-invoiceiq_sid (HttpOnly, Secure, SameSite=Lax) + __Host-invoiceiq_csrf

    Note over U,API: Subsequent API Requests (Same CloudFront Origin)
    U->>CF: POST /api/v1/batches (Cookie + X-CSRF-Token)
    CF->>AZ: API Gateway invokes SessionCookieAuthorizer
    AZ->>DDB: GetItem by SHA-256(__Host-invoiceiq_sid)
    AZ->>AZ: Check hard & idle expiry + constant-time verify X-CSRF-Token
    alt IdToken Expired or Within 60s of Expiry
        AZ->>Cog: InitiateAuth (REFRESH_TOKEN_AUTH + SECRET_HASH)
        Cog-->>AZ: Fresh IdToken + AccessToken
        AZ->>DDB: Update rotated tokens & slide idle_expires_at
    end
    AZ-->>API: isAuthorized: true + context {sub, email, custom:tenant_id}
    API-->>U: 200 JSON (Cache-Control: no-store)

    Note over U,DDB: Sign Out & Revocation
    U->>CF: POST /auth/logout (Cookie + X-CSRF-Token)
    BFF->>DDB: Verify CSRF token
    BFF->>Cog: RevokeToken (invalidate RefreshToken)
    BFF->>DDB: DeleteItem session row
    BFF-->>U: Set-Cookie Max-Age=0 (expire cookies)
```
