# 07 — 5-Invoice Batch Lifecycle Mapped to AWS Services & Resources

Exact AWS service mapping for the 5-invoice flow: shows **which AWS resource** handles every request, **why** it is used, and **where** state/observability is recorded.

```mermaid
flowchart TB
    User["User Browser (https://d1w213g8lhfzmf.cloudfront.net)"]

    subgraph EdgeGate["1. Single-Origin Edge, Auth & API Routing"]
        CF["Amazon CloudFront (FrontendDistribution) + S3 FrontendBucket (OAC)"]
        ApiGw["Amazon API Gateway HTTP API v2 (InvoiceIQHttpApi)"]
        AuthZ["AWS Lambda: SessionAuthorizerFunction + DynamoDB SessionsTable + Amazon Cognito"]
    end

    subgraph Ingestion["2. Batch Creation & 5-File Direct Upload"]
        BatchFn["AWS Lambda: BatchManagerFunction + SharedCodeLayer + DependenciesLayer"]
        DDB_B["Amazon DynamoDB: BatchesTable (tenant_id PK, batch_id SK)"]
        DDB_I["Amazon DynamoDB: InvoicesTable (+ invoice_id-index GSI)"]
        S3Docs["Amazon S3: DocumentsBucket (SSE-AES256 + 30d raw-extraction Lifecycle)"]
    end

    subgraph Orchestration["3. Serverless Fan-Out & Multi-Provider OCR"]
        SFN["AWS Step Functions: InvoiceProcessingStateMachine (Map MaxConcurrency=3, .waitForTaskToken)"]
        StarterFn["AWS Lambda: InvoiceStarterFunction (IAM: Textract, Bedrock, S3, DDB, SFN)"]
        Textract["Amazon Textract (StartExpenseAnalysis / GetExpenseAnalysis)"]
        Bedrock["Amazon Bedrock (Nova Lite Converse API - Fallback 1)"]
        Groq["External Groq API (Vision Llama 4 Scout + Stage E Enrichment via Secrets Manager / Env)"]
        DDB_Tx["Amazon DynamoDB: TextractJobsTable (TaskToken + TTL auto-cleanup)"]
    end

    subgraph AsyncBus["4. Event-Driven Callback & Deduplication"]
        SNS["Amazon SNS: TextractEventsTopic (Published by TextractSnsPublishRole)"]
        SQS["Amazon SQS: TextractCompletionQueue (BatchSize=5) + TextractCompletionDLQ (MaxReceive=3)"]
        CompFn["AWS Lambda: TextractCompletionFunction"]
    end

    subgraph ReviewExport["5. Finalization, Human Review & Excel Download"]
        FinalFn["AWS Lambda: BatchFinalizerFunction (Batch-wide duplicate check)"]
        ReviewFn["AWS Lambda: ReviewManagerFunction (Optimistic locking on InvoicesTable)"]
        ExcelFn["AWS Lambda: ExcelGeneratorFunction (1024 MB RAM, openpyxl 6-sheet .xlsx)"]
    end

    subgraph Ops["6. Observability & Billing Protection (Always Active)"]
        CW["Amazon CloudWatch: 8 Lambda Log Groups (30d), InvoiceIQDashboard, TextractDLQAlarm"]
        Budget["AWS Budgets: CreditProtectionBudget (80% monthly threshold email alert)"]
    end

    User -->|"1. HTTPS /* loads React UI"| CF
    User -->|"2. HTTPS /api/v1/* + __Host-invoiceiq_sid + X-CSRF-Token"| CF --> ApiGw
    ApiGw -->|"3. Auth check & transparent token refresh"| AuthZ

    ApiGw -->|"4. Create batch + 5 presigned PUT URLs"| BatchFn
    BatchFn --> DDB_B
    BatchFn --> DDB_I
    User -->|"5. 5 parallel Direct S3 PUTs (bypasses Lambda 6MB limit)"| S3Docs

    BatchFn -->|"6. StartExecution (5 invoice payloads)"| SFN
    SFN -->|"7. Invoke x3 parallel with waitForTaskToken"| StarterFn
    StarterFn -->|"8a. Start async OCR"| Textract
    StarterFn -->|"8b. Silent Fallback if Textract fails"| Bedrock
    StarterFn -->|"8c. Silent Fallback if Bedrock fails"| Groq
    StarterFn -->|"9. Store TaskToken"| DDB_Tx

    Textract -->|"10. Job completion event"| SNS --> SQS -->|"11. Event Source trigger"| CompFn
    CompFn -->|"12a. Fetch ExpenseAnalysis"| Textract
    CompFn -->|"12b. Fallback if FAILED/empty"| Bedrock
    CompFn -->|"12c. Fallback / AI Normalize"| Groq
    CompFn -->|"13. Archive raw JSON"| S3Docs
    CompFn -->|"14. Save validated Invoice + counters"| DDB_I
    CompFn --> DDB_B
    CompFn -->|"15. SendTaskSuccess(TaskToken)"| SFN

    SFN -->|"16. After all 5 TaskTokens complete"| FinalFn
    FinalFn --> DDB_I
    FinalFn --> DDB_B

    ApiGw -->|"17. PATCH / Approve / Reject / Complete Review"| ReviewFn
    ReviewFn --> DDB_I
    ReviewFn --> DDB_B

    ApiGw -->|"18. POST /exports/final -> Build .xlsx -> Save metadata"| ExcelFn
    ExcelFn --> DDB_I
    ExcelFn --> DDB_B
    ExcelFn -->|"19. Put .xlsx + Presigned Download URL"| S3Docs
    User -->|"20. Direct S3 GET downloads Workbook.xlsx"| S3Docs

    BatchFn -.-> CW
    StarterFn -.-> CW
    CompFn -.-> CW
    SQS -.->|"DLQ > 0 triggers alarm"| CW
    CW -.-> Budget
```
