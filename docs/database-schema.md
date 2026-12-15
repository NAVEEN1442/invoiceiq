# InvoiceIQ — DynamoDB & S3 Schema

## 1. DynamoDB Tables (`PAY_PER_REQUEST`)

### `invoiceiq-batches-{env}`
- **Partition Key**: `tenant_id` (`S`, e.g. `TENANT#<cognito_sub>`)
- **Sort Key**: `batch_id` (`S`, e.g. `BATCH-2026-001` or `EXPORT#<batch_id>#<export_id>` for export metadata)
- **Batch Attributes**: `batch_name`, `total_files`, `completed_files`, `failed_files`, `review_required`, `status`, `created_at`, `updated_at`

### `invoiceiq-invoices-{env}`
- **Partition Key**: `batch_id` (`S`)
- **Sort Key**: `invoice_id` (`S`)
- **GSI**: `invoice_id-index` (PK: `invoice_id`) for direct lookup via `/api/v1/invoices/{invoiceId}`
- **Attributes**: `source_file_key`, `source_filename`, `page_count`, `source_pages`, `page_associations`, `vendor`, `buyer`, `invoice_number`, `invoice_date`, `due_date`, `place_of_supply`, `place_of_supply_code`, `tax_regime`, `tax` (stored with DynamoDB `Decimal`), `currency`, `line_items`, `confidence`, `uncertain_fields`, `validation_errors`, `validation_status`, `review_status`, `status`, `corrections`, `is_duplicate`, `ai_enriched`, `ai_suggestions`, `version` (optimistic locking), `updated_at`.

### `invoiceiq-textract-jobs-{env}`
- **Partition Key**: `textract_job_id` (`S`)
- **TTL Attribute**: `expires_at` (`N`, 7-day automatic cleanup)
- **Attributes**: `tenant_id`, `batch_id`, `invoice_id`, `source_file_key`, `source_filename`, `task_token` (sensitive, never logged or exposed via API), `status` (`IN_PROGRESS` → `SUCCEEDED`/`FAILED` via atomic conditional update).

## 2. S3 Layout (`invoiceiq-documents-{env}-{account_id}`)
- `private/{tenant_id}/{batch_id}/uploads/{invoice_id}_{filename}` — Raw uploaded PDF/JPG/PNG
- `private/{tenant_id}/{batch_id}/raw-extraction/{invoice_id}.json` — Full Textract `ExpenseDocuments` JSON (avoids 400 KB DynamoDB item limit; lifecycle-expired after 30 days for `temp` tagged objects)
- `private/{tenant_id}/{batch_id}/exports/{export_id}.xlsx` — Generated Draft & Final Excel workbooks
