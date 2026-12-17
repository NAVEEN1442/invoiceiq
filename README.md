# InvoiceIQ — Serverless Indian GST Invoice Extraction, Validation & Excel Platform

**InvoiceIQ** is a serverless, multi-tenant Indian GST Accounts Payable automation platform. It ingests PDF/JPG/PNG invoices (up to 50 per batch), extracts header and line-item financials through an ordered **Amazon Textract → Amazon Bedrock → Groq Vision** fallback chain, runs deterministic Indian GST compliance validation (`Decimal` precision + Mod-36 GSTIN checksums + duplicate detection), provides a split-screen human review workflow with optimistic concurrency locking, and generates formatted 6-sheet Excel workbooks.

---

## Key Architecture & Engineering Highlights

* **Clean / Hexagonal Backend Architecture (`backend/core/` + `backend/services/`)**
  * **`domains/`** holds pure business rules (`schemas`, `gst`, `calculations`, `review`, `enrichment`, `exports`, `extraction`) with **zero `boto3`, `FastAPI`, or `infra` dependencies**, enforced automatically by architecture boundary tests.
  * **`infra/`** holds AWS SDK clients (`dynamo_store`, `textract`, `secrets`, `step_functions`), API Gateway v2 HTTP adapters, BFF cookie/CSRF security primitives, and OCR orchestration.
  * **`services/`** deploys **8 isolated AWS Lambda functions**, each zipped with only its own `handler.py` while sharing `domains/` + `infra/` via **`SharedCodeLayer`** and pinned runtime dependencies via **`DependenciesLayer`**.
* **Enterprise BFF Authentication (`HttpOnly; Secure; SameSite=Lax`)**
  * Zero JWTs or refresh tokens stored in browser JS, `localStorage`, or `sessionStorage`.
  * CloudFront serves the static Next.js export (`/`), auth endpoints (`/auth/*`), and API endpoints (`/api/*`) under **one HTTPS origin**, eliminating cross-site CORS/cookie issues.
  * Confidential Cognito App Client (`GenerateSecret: true`, `PreventUserExistenceErrors: ENABLED`, `EnableTokenRevocation: true`) stores Cognito tokens encrypted at rest in DynamoDB `SessionsTable` keyed by **SHA-256 session ID hashes** with TTL auto-purge.
  * `SessionAuthorizerFunction` validates cookies, idle/absolute timeouts, and constant-time **`X-CSRF-Token`** headers on mutating routes, while silently refreshing expiring tokens server-side (`REFRESH_TOKEN_AUTH`).
* **Resilient Multi-Provider OCR Pipeline**
  * Configurable ordered fallback chain (`OCR_PROVIDER=auto`, default `textract,bedrock,groq`) across **Amazon Textract** (`StartExpenseAnalysis` / `GetExpenseAnalysis`), **Amazon Bedrock Converse** (`us.amazon.nova-lite-v1:0`), and **Groq Vision** (`meta-llama/llama-4-scout-17b-16e-instruct`), plus local offline PDF/image extraction for zero-cost local development.
* **Privacy-Minimized AI Enrichment & Deterministic Financial Guardrails**
  * Optional Groq LLM normalization (`llama-3.3-70b-versatile`) sends only line-item descriptions and HSN/SAC hints—never GSTINs, invoice numbers, party names, or monetary amounts—and blocks AI overwrites on protected financial/tax fields.
* **Async Orchestration & Idempotency**
  * AWS Step Functions `Map` workflow (`MaxConcurrency: 3`) with `.waitForTaskToken` callbacks over SNS + SQS + DLQ, DynamoDB conditional job claims (`claim_textract_job`), and S3 30-day raw-extraction lifecycle expiry.

---

## Architecture Flow & Diagrams

![InvoiceIQ Architecture Diagram](flow-diag/mermaid-diagram.svg)

Deep-dive Mermaid diagrams are available in [`flow-diag/`](flow-diag/README.md):
* [01. Full AWS System Architecture](flow-diag/01-system-architecture.md)
* [02. Enterprise BFF Authentication & HttpOnly Cookie Flow](flow-diag/02-auth-bff-cookie-flow.md)
* [03. Invoice OCR Fallback, Step Functions & Human Review Pipeline](flow-diag/03-invoice-ocr-and-review-pipeline.md)
* [04. Backend Clean Architecture & Isolated SAM Packaging](flow-diag/04-clean-architecture-and-lambda-packaging.md)
* [05. Dual-Remote Git & Modular Azure DevOps CI/CD](flow-diag/05-cicd-azure-github-pipeline.md)
* [06. 5-Invoice Batch Function Flow & State Effects](flow-diag/06-batch-5-invoices-function-flow.md)
* [07. 5-Invoice Batch Mapped to Every AWS Service](flow-diag/07-batch-5-invoices-aws-architecture-flow.md)

```text
Browser (Next.js Static Export)
  │
  ▼  HTTPS (Single CloudFront Origin + Security Headers)
Amazon CloudFront (FrontendDistribution)
  ├── /*       ──▶ S3 FrontendBucket (Origin Access Control / OAC)
  ├── /auth/*  ──▶ HTTP API Gateway ─▶ AuthBffFunction ─▶ Cognito Confidential Client + DynamoDB SessionsTable
  └── /api/*   ──▶ HTTP API Gateway ─▶ SessionAuthorizerFunction (Cookie + CSRF + Server-Side Token Refresh)
                                           ├── BatchManagerFunction      ──▶ S3 Presigned URLs, Batches/Invoices DDB, Step Functions
                                           ├── ReviewManagerFunction     ──▶ Optimistic Locking Corrections, Approve/Reject
                                           └── ExcelGeneratorFunction    ──▶ 6-Sheet openpyxl Workbook ─▶ S3 Presigned Download

Step Functions (InvoiceProcessingStateMachine, Map MaxConcurrency=3, .waitForTaskToken)
  ├──▶ InvoiceStarterFunction (Textract StartExpenseAnalysis, silent fallback to Bedrock / Groq)
  │       └─▶ Textract ─▶ SNS (TextractEventsTopic) ─▶ SQS (+ DLQ) ─▶ TextractCompletionFunction (Step Functions TaskSuccess)
  └──▶ BatchFinalizerFunction (Batch-wide duplicate detection & summary counters)
```

---

## AWS Services Used (16 Services)

| Category | AWS Services & Roles |
| :--- | :--- |
| **Compute & API** | **AWS Lambda** (8 isolated functions + `DependenciesLayer` & `SharedCodeLayer`), **Amazon API Gateway HTTP API v2** (`SessionCookieAuthorizer`), **AWS Step Functions** (`.waitForTaskToken` orchestration) |
| **AI & OCR** | **Amazon Textract** (`StartExpenseAnalysis` / `GetExpenseAnalysis`), **Amazon Bedrock** (`Converse` multimodal OCR fallback) |
| **Storage & Database** | **Amazon S3** (private `DocumentsBucket`, private `FrontendBucket`, SAM artifacts), **Amazon DynamoDB** (4 Pay-Per-Request tables: `BatchesTable`, `InvoicesTable` with GSI, `TextractJobsTable` with TTL, `SessionsTable` encrypted + TTL) |
| **Messaging** | **Amazon SNS** (`TextractEventsTopic`), **Amazon SQS** (`TextractCompletionQueue` + `TextractCompletionDLQ`) |
| **Security & Edge** | **Amazon Cognito** (`UserPool`, `UserPoolDomain`, `UserPoolClient`, confidential `UserPoolBffClient`), **Amazon CloudFront** (OAC + URI rewrite CloudFront Function + Security Headers + `/api/*` & `/auth/*` routing), **AWS IAM** (least-privilege per-Lambda policies), **AWS Secrets Manager** (optional `GROQ_SECRET_ARN`) |
| **IaC, Ops & Cost** | **AWS SAM / CloudFormation**, **Amazon CloudWatch** (8 Log Groups, `InvoiceIQDashboard`, `TextractDLQAlarm`), **AWS Budgets** (`CreditProtectionBudget`) |

---

## Tech Stack

* **Backend:** Python 3.13, FastAPI, Pydantic v2, `boto3`, `openpyxl`, `pypdf`, `pdfplumber`, `PyMuPDF`, `Pillow`, `ReportLab`, `groq`, `pytest`, `ruff`
* **Frontend:** Next.js 15 (App Router, static export), React, TypeScript, Tailwind CSS, `lucide-react`
* **CI/CD:** Modular **Azure DevOps Pipelines** (`.azuredevops/pipelines/templates/` + `azure-pipelines.yml`) & **GitHub Actions** (`.github/workflows/ci.yml`, `deploy.yml`)

---

## Project Structure

```text
invoiceiq/
├── .azuredevops/
│   └── pipelines/                 # ci.yml, cd-{dev,staging,production}.yml + reusable templates/
├── .github/workflows/             # GitHub Actions CI & OIDC AWS deployment
├── backend/
│   ├── core/                      # Packaged into AWS SharedCodeLayer (/opt/python)
│   │   ├── domains/               # Pure GST/invoice business logic (zero boto3/infra imports)
│   │   │   ├── calculations/      # Arithmetic checks, duplicate detection, exception summaries
│   │   │   ├── enrichment/        # Privacy-minimized Groq normalization & guardrails
│   │   │   ├── exports/           # 6-sheet formatted openpyxl Excel register generator
│   │   │   ├── extraction/        # Pure Textract payload parser & local invoice extractor
│   │   │   ├── gst/               # State code lookup, PAN extraction, Mod-36 GSTIN validation
│   │   │   ├── review/            # Optimistic-locked corrections, approve/reject, batch sign-off
│   │   │   ├── schemas/           # Pydantic v2 models & status enums
│   │   │   └── utils/             # Decimal rounding, Indian date parsing
│   │   └── infra/                 # AWS, HTTP, security, config, and OCR adapters
│   │       ├── aws/               # DynamoDB/S3 store, Textract, Secrets Manager, Step Functions
│   │       ├── http/              # API Gateway HTTP API v2 event & response helpers
│   │       ├── ocr/               # Fallback chain, Bedrock/Groq vision, batch pipeline
│   │       ├── security/          # SHA-256 session hashing, __Host- cookies, CSRF, Cognito refresh
│   │       └── config.py
│   ├── services/                  # One isolated CodeUri folder per Lambda + local FastAPI
│   │   ├── auth/{authorizer,bff}/handler.py
│   │   ├── batches/manager/handler.py
│   │   ├── extraction/textract_completion/handler.py
│   │   ├── invoices/starter/handler.py
│   │   ├── reporting/excel_generator/handler.py
│   │   ├── review/manager/handler.py
│   │   └── local_api/app.py
│   ├── tests/
│   │   ├── unit/                  # GSTIN, validation, enrichment, Excel, Vision OCR tests
│   │   ├── integration/           # FastAPI review/export API, SAM, DynamoDB, BFF session/CSRF tests
│   │   └── architecture/          # Enforces domain purity (no boto3/infra in domains/)
│   └── cli.py                     # CLI (`process` and `serve` commands)
├── frontend/
│   └── src/
│       ├── app/                   # Dashboard (/), Batches (/batches), Review (/review), Reports (/reports)
│       ├── features/auth/         # AuthBar & BFF CognitoLoginScreen (zero browser tokens)
│       ├── components/{layout,ui}/# AppShell sidebar, StatusBadge, ToastProvider
│       ├── lib/                   # Same-origin cookie API client (`api.ts`) & BFF auth client (`auth.ts`)
│       └── types/                 # TypeScript domain contracts
├── infrastructure/
│   ├── template.yaml              # AWS SAM stack (Lambda isolation, Layers, BFF, CloudFront, Monitoring)
│   ├── state-machine.asl.json     # Step Functions Map + waitForTaskToken definition
│   ├── layers/deps/requirements.txt
│   └── environments/              # dev.json, staging.json, prod.json parameter presets
├── docs/                          # API.md, HLD.md, database-schema.md, ADR/
├── scripts/                       # Synthetic GST invoice generator, benchmark, AWS cost estimator
├── azure-pipelines.yml            # Root Azure DevOps entrypoint calling .azuredevops/pipelines/templates/
└── pyproject.toml
```

---

## API Overview

* **Authentication (BFF — Public HTTP API routes, `HttpOnly; Secure` cookie session):**
  * `POST /auth/login` · `POST /auth/new-password` · `GET /auth/me` · `POST /auth/logout`
* **Batches & Invoices (Protected by `SessionCookieAuthorizer` + `X-CSRF-Token` on mutations):**
  * `POST /api/v1/batches` · `GET /api/v1/batches` · `GET /api/v1/batches/{batchId}`
  * `POST /api/v1/batches/{batchId}/uploads` · `POST /api/v1/batches/{batchId}/complete` · `GET /api/v1/batches/{batchId}/status`
  * `GET /api/v1/batches/{batchId}/invoices` · `GET /api/v1/invoices/{invoiceId}` · `GET /api/v1/invoices/{invoiceId}/source`
* **Human Review & Exports:**
  * `PATCH /api/v1/invoices/{invoiceId}` · `POST /api/v1/invoices/{invoiceId}/approve` · `POST /api/v1/invoices/{invoiceId}/reject` · `POST /api/v1/batches/{batchId}/review/complete`
  * `POST /api/v1/batches/{batchId}/exports` · `POST /api/v1/batches/{batchId}/exports/final` · `GET /api/v1/batches/{batchId}/exports` · `GET /api/v1/exports/{exportId}/download`

---

## Quick Start (Local Mode — Zero AWS Spend)

### 1. Install Python Environment
```powershell
python -m pip install -e ".[dev]"
```

### 2. Generate Sample GST Invoices & Run CLI Pipeline
```powershell
python scripts/generate_sample_invoices.py
python -m backend.cli process --input-dir sample-invoices --output-dir output --batch-id BATCH-2026-001 --enable-ai
```

### 3. Run Full-Stack Web App Locally (FastAPI + Next.js)
Copy `frontend/.env.example` to `frontend/.env.local` (`NEXT_PUBLIC_API_URL=http://127.0.0.1:8000`, `NEXT_PUBLIC_AUTH_MODE=local`).

Terminal 1 — Backend API (`http://127.0.0.1:8000`):
```powershell
python -m backend.cli serve
```

Terminal 2 — Frontend UI (`http://localhost:3000`):
```powershell
cd frontend
npm ci
npm run dev
```

---

## Verification, Linting & Cost Estimation

```powershell
# Backend tests (unit, integration, and architecture boundary checks)
python -m pytest -v

# Python linting
python -m ruff check backend scripts

# SAM template validation
sam validate --template-file infrastructure/template.yaml --region us-east-1

# Frontend typecheck & static production build
cd frontend
npx next typegen
npx tsc --noEmit
npm run build

# Estimate AWS batch variable cost
python scripts/estimate_batch_cost.py --invoices 50 --avg-pages 1.5
```

---

## Cloud Deployment (AWS SAM + CI/CD)

* **Azure DevOps (`azure-pipelines.yml`)**: Runs `BackendTests` + `FrontendBuild` in parallel, installs standalone AWS CLI v2 & SAM CLI, builds & deploys `infrastructure/template.yaml`, builds `frontend/out` with `NEXT_PUBLIC_API_URL=""` (same-origin CloudFront routing) and `NEXT_PUBLIC_AUTH_MODE="cognito"`, syncs to private S3, and invalidates CloudFront (`/*`).
* **GitHub Actions (`.github/workflows/deploy.yml`)**: Supports manual OIDC AWS deployment across `dev`, `staging`, and `prod`.

---

## Documentation

* [High-Level Design (HLD)](docs/HLD.md)
* [API Reference](docs/API.md)
* [DynamoDB & S3 Schema](docs/database-schema.md)
* [ADR 001: AWS Region & Async Textract](docs/ADR/001-aws-region-and-textract-async.md)
* [ADR 002: CloudFront OAC & S3 Presigned Flows](docs/ADR/002-cloudfront-oac-and-s3-presigned-flows.md)
