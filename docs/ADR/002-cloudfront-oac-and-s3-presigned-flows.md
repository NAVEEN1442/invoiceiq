# ADR 002: CloudFront OAC for Static Frontend & Presigned S3 URLs for Financial Documents

## Status
Accepted

## Context
Financial invoices and generated Excel registers are sensitive tenant documents that must never reside in publicly accessible S3 buckets, while the Next.js frontend must load fast over HTTPS.

## Decision
1. Build Next.js with `output: "export"` and host static assets in a private S3 bucket (`BlockPublicAcls: true`) fronted by CloudFront with Origin Access Control (`OAC`), a viewer-request CloudFront Function resolving `/route/` → `/route/index.html`, and strict security response headers (`HSTS`, `nosniff`, `SAMEORIGIN`).
2. Keep all invoice uploads, source previews, and Excel downloads strictly on `invoiceiq-documents` using short-lived (`PRESIGNED_URL_TTL_SECONDS=900`) S3 presigned URLs scoped per `tenant_id` and `batch_id`.
3. Drive all AWS account-specific values (API URL, Cognito domain/client ID, bucket names, Secrets Manager ARNs) from environment variables and SAM parameters rather than committing configs into source.
