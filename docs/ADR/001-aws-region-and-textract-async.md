# ADR 001: Primary AWS Region (`us-east-1`) and Asynchronous Textract Callbacks

## Status
Accepted (v1 Prototype & Initial Production Architecture)

## Context
InvoiceIQ requires asynchronous multi-page invoice OCR (`StartExpenseAnalysis` / `GetExpenseAnalysis`) with SNS completion notifications so Lambdas never sleep/poll. AWS regional quota documentation does not list asynchronous Textract Expense Analysis in `ap-south-1` (Mumbai), whereas `us-east-1` (N. Virginia) supports it with mature Step Functions + SNS/SQS integration.

## Decision
1. Deploy v1 serverless stack to `us-east-1` via environment-configured SAM parameters.
2. Use Step Functions `Map` (`MaxConcurrency: 3`) with `.waitForTaskToken` callbacks (`invoice_starter` → Textract → SNS → SQS → `textract_completion` → `SendTaskSuccess`).
3. Enforce PDF integrity & `MAX_PDF_PAGES` (20) pre-check before calling Textract to protect promotional credits.

## Consequences
- Zero Lambda idle polling cost.
- Before onboarding regulated Indian enterprise customers requiring strict in-country data residency, revisit region selection and data-handling agreements once Textract Expense Analysis async APIs are available in `ap-south-1`.
