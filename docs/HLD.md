# InvoiceIQ — High-Level Design (HLD)

This document captures the finalized production architecture and implementation milestones for **InvoiceIQ**, an AI-powered Indian GST invoice processing platform built on an AWS serverless stack.

## 1. Product Requirements
- **Invoice type**: Indian GST invoices (digital PDFs and scanned PDF/JPG/PNG, single-page and multi-page)
- **Batch capacity**: Up to 50 invoices per batch
- **Core stack**: Python + AWS Lambda, Step Functions, Amazon Textract (`StartExpenseAnalysis` / `GetExpenseAnalysis`), Groq API (optional enrichment), SQS/SNS, DynamoDB, S3, Next.js + CloudFront, `openpyxl`
- **Boundaries**: One uploaded file represents one invoice. Format and arithmetic checks only (no live GST portal registration verification in v1).

## 2. Milestones
1. **Milestone 1 — Local invoice extraction engine**: Pydantic schemas, Textract `ExpenseDocument` parser + local zero-credit extractor, GSTIN extraction & validation, GST arithmetic verification, 6-sheet Excel workbook generation, 5 synthetic sample invoices.
2. **Milestone 2 — Validation engine & Groq normalization**
3. **Milestone 3 — AWS foundations (SAM, S3, DynamoDB, API Gateway, Cognito)**
4. **Milestone 4 — Distributed processing (Step Functions async callback with SNS/SQS)**
5. **Milestone 5 — Human review UI & draft/final exports**
6. **Milestone 6 — CloudFront, CI/CD, observability & load testing**
