# InvoiceIQ — REST API Reference (`/api/v1`)

All endpoints require a Cognito JWT `Authorization: Bearer <token>` header in AWS API Gateway mode (tenant scoped via `custom:tenant_id` or `sub`), or `X-Tenant-Id` in local FastAPI dev mode.

## Batch & Processing Endpoints
| Method | Path | Handler | Purpose |
| --- | --- | --- | --- |
| `POST` | `/api/v1/batches` | `batch_manager` | Create batch (`batch_name`, `expected_files` 1..50) |
| `GET` | `/api/v1/batches` | `batch_manager` | List tenant batches |
| `GET` | `/api/v1/batches/{batchId}` | `batch_manager` | Get batch details & exception summary |
| `POST` | `/api/v1/batches/{batchId}/uploads` | `batch_manager` | Issue short-lived presigned S3 PUT URLs (or accept multipart locally) |
| `POST` | `/api/v1/batches/{batchId}/complete` | `batch_manager` | Start Step Functions batch workflow |
| `GET` | `/api/v1/batches/{batchId}/status` | `batch_manager` | Batch progress & exception summary |
| `GET` | `/api/v1/batches/{batchId}/invoices` | `batch_manager` | List extracted invoices in batch |
| `GET` | `/api/v1/invoices/{invoiceId}` | `batch_manager` | Get single invoice record |
| `GET` | `/api/v1/invoices/{invoiceId}/source` | `batch_manager` | Get presigned S3 source preview URL (or stream locally) |

## Human Review Endpoints
| Method | Path | Handler | Purpose |
| --- | --- | --- | --- |
| `PATCH` | `/api/v1/invoices/{invoiceId}` | `review_manager` | Apply manual corrections with optimistic locking (`version`, returns `409` on conflict) |
| `POST` | `/api/v1/invoices/{invoiceId}/approve` | `review_manager` | Approve invoice (`ReviewStatus.APPROVED`) |
| `POST` | `/api/v1/invoices/{invoiceId}/reject` | `review_manager` | Flag invoice for follow-up |
| `POST` | `/api/v1/batches/{batchId}/review/complete` | `review_manager` | Mark batch `REVIEW_COMPLETED` |

## Excel Export Endpoints
| Method | Path | Handler | Purpose |
| --- | --- | --- | --- |
| `POST` | `/api/v1/batches/{batchId}/exports` | `excel_generator` | Generate 6-sheet Draft workbook (`InvoiceIQ_Draft_<batchId>.xlsx`) |
| `POST` | `/api/v1/batches/{batchId}/exports/final` | `excel_generator` | Generate 6-sheet Final workbook (`InvoiceIQ_Final_<batchId>.xlsx`) |
| `GET` | `/api/v1/batches/{batchId}/exports` | `excel_generator` | List generated exports for batch |
| `GET` | `/api/v1/exports/{exportId}/download` | `excel_generator` | Get presigned S3 download URL (or download file locally) |
