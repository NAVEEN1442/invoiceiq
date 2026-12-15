# InvoiceIQ

AI-powered Indian GST invoice processing platform that converts up to 50 uploaded PDF/JPG/PNG invoices into a structured, validated, and downloadable Excel workbook.

## Project Structure

- `backend/shared/` — Domain Pydantic v2 schemas, Indian GSTIN validator (format, state code, PAN, mod-36 checksum), `Decimal` GST arithmetic validator, AWS Textract `ExpenseDocuments` parser + `boto3` client, optional privacy-minimized Groq AI enrichment, human review service with optimistic locking, and 6-sheet `openpyxl` Excel generator.
- `backend/functions/` — AWS Lambda handlers (`batch_manager`, `invoice_starter`, `textract_completion`, `review_manager`, `excel_generator`).
- `backend/api/` — Local FastAPI REST server implementing `/api/v1` endpoints.
- `frontend/` — Next.js + Tailwind CSS static-export application (Dashboard, Bulk Upload, Split-Screen Invoice Review, Reports & Excel Exports).
- `infrastructure/` — AWS SAM `template.yaml` (S3, DynamoDB, Cognito, HTTP API Gateway, SNS/SQS+DLQ, Step Functions `state-machine.asl.json`, CloudFront OAC, CloudWatch Dashboard & DLQ Alarm, AWS Budget alert).
- `.github/workflows/` — GitHub Actions CI (`ci.yml`) and OIDC AWS deployment (`deploy.yml`).

## Quick Start (Local, Zero AWS Spend)

### 1. Generate Sample GST Invoices & Run CLI Pipeline
```powershell
python scripts/generate_sample_invoices.py
python -m backend.cli process --input-dir sample-invoices --output-dir output --batch-id BATCH-2026-001 --enable-ai
```

### 2. Run Full-Stack Web App Locally (FastAPI + Next.js)
Terminal 1 (Backend API on `http://127.0.0.1:8000`):
```powershell
python -m backend.cli serve
```
Terminal 2 (Next.js UI on `http://localhost:3000`):
```powershell
cd frontend
npm install
npm run dev
```

### 3. Run Tests, Linter & Cost Estimator
```powershell
python -m pytest -v
python -m ruff check backend scripts
python scripts/estimate_batch_cost.py --invoices 50 --avg-pages 1.5
```
