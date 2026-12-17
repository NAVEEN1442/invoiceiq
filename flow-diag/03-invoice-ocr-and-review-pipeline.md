# 03 — Invoice OCR Fallback, Step Functions & Human Review Pipeline

Uploads go directly to private S3 via presigned PUT URLs. Step Functions fans out processing across invoices in parallel (`MaxConcurrency: 3`) using `.waitForTaskToken` and an ordered OCR fallback chain (`textract -> bedrock -> groq`).

```mermaid
flowchart TD
    Upload["1. Browser requests presigned PUT URLs via POST /api/v1/batches/id/uploads"]
    S3Put["2. Browser uploads PDF/PNG/JPG directly to S3 DocumentsBucket"]
    Kickoff["3. POST /api/v1/batches/id/complete starts Step Functions execution"]

    Map["4. Step Functions ProcessInvoicesMap (MaxConcurrency = 3, .waitForTaskToken)"]
    Starter["5. InvoiceStarterFunction resolves OCR chain: textract -> bedrock -> groq"]

    TryTx{"Start Amazon Textract Async Job?"}
    TxStart["StartExpenseAnalysis + save TaskToken in TextractJobsTable"]
    TxEvent["SNS -> SQS -> TextractCompletionFunction claims job atomically"]
    TxOk{"Textract SUCCEEDED & non-empty?"}

    Bedrock["Fallback 1: Amazon Bedrock Converse (Nova Lite)"]
    BedrockOk{"Bedrock succeeded?"}
    GroqOCR["Fallback 2: Groq Vision (Llama 4 Scout)"]
    GroqOk{"Groq succeeded?"}
    MarkFail["Mark Invoice FAILED (isolates error so batch continues)"]

    Post["6. persist_and_resume_step_functions"]
    Validate["GSTIN Mod-36 Checksum + Decimal Arithmetic Rules"]
    Enrich["Optional Privacy-Minimized Groq Enrichment (no PII/GSTIN/amounts sent)"]
    Save["Save Raw JSON to S3 + InvoiceRecord to DynamoDB + SendTaskSuccess"]

    Finalize["7. BatchFinalizerFunction: Duplicate Detection & Final Batch Counters"]
    Review["8. Split-Screen Human Review (Optimistic Lock version check, Approve / Reject)"]
    Excel["9. ExcelGeneratorFunction builds 6-Sheet GST Workbook -> S3 Presigned Download"]

    Upload --> S3Put --> Kickoff --> Map --> Starter --> TryTx
    TryTx -->|"Started"| TxStart --> TxEvent --> TxOk
    TryTx -->|"Start Failed / Skipped"| Bedrock
    TxOk -->|"Yes"| Post
    TxOk -->|"No - Silent Fallback"| Bedrock
    Bedrock --> BedrockOk
    BedrockOk -->|"Yes"| Post
    BedrockOk -->|"No - Silent Fallback"| GroqOCR --> GroqOk
    GroqOk -->|"Yes"| Post
    GroqOk -->|"No"| MarkFail --> Save

    Post --> Validate --> Enrich --> Save --> Finalize --> Review --> Excel
```
