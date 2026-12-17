# 06 — 5-Invoice Batch Lifecycle: Function-by-Function Flow & Side Effects

Traces every frontend call, backend handler, domain function, and resulting database/status change when a user uploads **5 invoices** and exports the final **6-sheet GST Excel workbook**.

```mermaid
flowchart TD
    Start(["User selects 5 invoice files in Batches UI"])

    subgraph Phase1["Phase 1: Batch Creation & Direct Upload (frontend/src/lib/api.ts -> batches/manager/handler.py)"]
        F1["createBatch(name, 5) -> POST /api/v1/batches + X-CSRF-Token"]
        B1["batch_manager.lambda_handler -> store.create_batch(BatchRecord)"]
        E1["Effect: BatchesTable row created, batch_id = BATCH-YYYYMMDD-XXXXXX, status = UPLOADING"]

        F2["uploadBatchFiles(batchId, files[1..5]) -> POST /api/v1/batches/id/uploads"]
        B2["Loop idx=1..5: validate ext/size -> create_presigned_upload_url() -> store.save_invoice(stub)"]
        E2["Effect: 5 InvoicesTable stubs (INV-001..INV-005, status = UPLOADED) + 5 signed S3 PUT URLs"]

        F3["Browser runs Promise.all(fetch PUT upload_url, file) for all 5 files"]
        E3["Effect: All 5 PDF/PNG/JPG objects saved in private/tenant/batch/uploads/"]
    end

    subgraph Phase2["Phase 2: Step Functions Fan-Out (MaxConcurrency = 3)"]
        F4["completeBatchProcessing(batchId) -> POST /api/v1/batches/id/complete"]
        B4["list_invoices() -> sfn.start_execution(5 items) -> batch.status = PROCESSING"]
        SFN["ProcessInvoicesMap fans out 3 concurrent workers with .waitForTaskToken"]

        Starter["invoices/starter/handler.lambda_handler(INV-00i + TaskToken)"]
        S_Effect["Effect: Inv status = PROCESSING; resolves OCR chain (textract, bedrock, groq)"]
        Fallback["extract_with_fallback() / TextractClient.start_expense_analysis_s3()"]

        TxCheck{"Async Textract started?"}
        TxJob["put_textract_job(job_id, TaskToken, ttl) in TextractJobsTable; Starter returns"]
        TxDone["Textract finishes -> SNS -> SQS -> textract_completion.lambda_handler"]
        Claim["store.claim_textract_job() atomic conditional write (blocks duplicate SQS retries)"]
        Parse["parse_expense_documents() OR silent fallback to extract_with_fallback(bedrock -> groq)"]
    end

    subgraph Phase3["Phase 3: Validation, Enrichment & Batch Finalization"]
        Persist["persist_and_resume_step_functions()"]
        Arch["store.put_json_object() saves raw extraction JSON to S3"]
        Val["validate_invoice(): Mod-36 GSTIN checksum, state codes, CGST/SGST/IGST, line/header math"]
        Enr{"ENABLE_AI == true?"}
        GroqEnr["enrich_invoice_with_groq(): sends descriptions only (no PII/GSTIN/amounts)"]
        SaveInv["store.save_invoice() + increment_batch_counters() + sfn.send_task_success(TaskToken)"]
        E_Inv["Effect per invoice: status = READY_FOR_REVIEW (passed), REVIEW_REQUIRED (warnings/errors), or FAILED"]

        MapDone["All 5 TaskTokens resolved -> Step Functions calls FinalizeBatch"]
        Fin["_finalize_batch_step() -> detect_duplicates(invoices[1..5])"]
        E_Fin["Effect: Duplicate invoices flagged; batch counters finalized; batch.status = REVIEW_PENDING (or COMPLETED)"]
    end

    subgraph Phase4["Phase 4: Human Review & 6-Sheet Excel Export"]
        UIRev["UI polls getBatchDetails() -> opens /review split-screen + resolveInvoiceSourceUrl()"]
        Patch["patchInvoiceCorrections(version, updates) -> PATCH /api/v1/invoices/id"]
        R_Patch["apply_invoice_corrections(): checks version (optimistic lock), writes corrections, re-runs validate_invoice(), version += 1"]
        Action["approveInvoice() or rejectInvoice() -> status = APPROVED or REJECTED"]
        CloseRev["completeBatchReview() -> complete_batch_review() -> batch.status = COMPLETED"]

        Exp["generateExport(batchId, FINAL) -> POST /api/v1/batches/id/exports/final"]
        GenXlsx["excel_generator.lambda_handler -> generate_excel_workbook() builds 6 sheets via openpyxl"]
        Sheets["6 Sheets: Invoice Register, Line Items, GST Summary, Vendor Summary, Exceptions, Metadata"]
        SaveExp["store.upload_file(.xlsx to S3) + store.save_export() + batch.status = EXPORTED"]
        DL["downloadExportFile() -> GET /api/v1/exports/id/download -> create_presigned_download_url() -> Browser downloads .xlsx"]
    end

    Start --> F1 --> B1 --> E1 --> F2 --> B2 --> E2 --> F3 --> E3
    E3 --> F4 --> B4 --> SFN --> Starter --> S_Effect --> Fallback --> TxCheck
    TxCheck -->|"Yes"| TxJob --> TxDone --> Claim --> Parse --> Persist
    TxCheck -->|"No - Bedrock/Groq ran sync"| Persist
    Persist --> Arch --> Val --> Enr
    Enr -->|"Yes"| GroqEnr --> SaveInv
    Enr -->|"No"| SaveInv
    SaveInv --> E_Inv --> MapDone --> Fin --> E_Fin
    E_Fin --> UIRev --> Patch --> R_Patch --> Action --> CloseRev
    CloseRev --> Exp --> GenXlsx --> Sheets --> SaveExp --> DL
```
