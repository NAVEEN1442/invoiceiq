# 01 — Full AWS Serverless System Architecture

CloudFront acts as the single HTTPS entry point, serving static Next.js assets from S3 (via OAC) and forwarding `/auth/*` and `/api/*` same-origin to API Gateway HTTP API v2.

```mermaid
flowchart LR
    User["Browser User - Next.js Static App"]

    subgraph Edge["Amazon CloudFront - Single HTTPS Origin"]
        CF["FrontendDistribution - Security Headers + URI Rewrite"]
    end

    subgraph Hosting["Static Frontend"]
        S3Web["FrontendBucket - Private S3 + OAC"]
    end

    subgraph API["API Gateway HTTP API v2"]
        ApiGw["InvoiceIQHttpApi"]
        AuthZ["SessionCookieAuthorizer - EnableSimpleResponses"]
    end

    subgraph AuthZone["Authentication & Sessions"]
        AuthBff["AuthBffFunction - login, new-password, me, logout"]
        AuthFn["SessionAuthorizerFunction - Cookie, CSRF, Refresh"]
        Cognito["Cognito UserPool + UserPoolBffClient - GenerateSecret"]
        SessionsDDB["DynamoDB SessionsTable - SHA-256 Hash + TTL"]
    end

    subgraph CoreApis["API Compute - Isolated Lambdas + Layers"]
        BatchFn["BatchManagerFunction"]
        ReviewFn["ReviewManagerFunction"]
        ExcelFn["ExcelGeneratorFunction"]
        Layers["SharedCodeLayer + DependenciesLayer"]
    end

    subgraph AsyncPipe["Async Extraction & Orchestration"]
        SFN["Step Functions - InvoiceProcessingStateMachine"]
        StarterFn["InvoiceStarterFunction"]
        FinalizerFn["BatchFinalizerFunction"]
        SNS["SNS TextractEventsTopic"]
        SQS["SQS TextractCompletionQueue + DLQ"]
        CompFn["TextractCompletionFunction"]
    end

    subgraph AIProviders["Multi-Provider OCR & Enrichment"]
        Textract["Amazon Textract - ExpenseAnalysis"]
        Bedrock["Amazon Bedrock - Nova Lite Converse"]
        Groq["Groq Vision & LLM Enrichment API"]
    end

    subgraph Data["Data & Observability"]
        BatchesDDB["DynamoDB BatchesTable"]
        InvoicesDDB["DynamoDB InvoicesTable + invoice_id-index"]
        JobsDDB["DynamoDB TextractJobsTable + TTL"]
        DocsS3["S3 DocumentsBucket - PDFs, Raw JSON, Excel"]
        CW["CloudWatch Logs, Dashboard, DLQ Alarm + AWS Budget"]
    end

    User -->|"HTTPS /*"| CF
    CF -->|"Default /*"| S3Web
    CF -->|"/auth/*"| ApiGw
    CF -->|"/api/*"| ApiGw
    User -.->|"Direct Presigned PUT / GET"| DocsS3

    ApiGw -->|"/auth/*"| AuthBff
    ApiGw -->|"/api/* Auth Check"| AuthZ
    AuthZ --> AuthFn
    AuthFn --> SessionsDDB
    AuthFn -->|"REFRESH_TOKEN_AUTH"| Cognito
    AuthBff --> Cognito
    AuthBff --> SessionsDDB

    ApiGw --> BatchFn
    ApiGw --> ReviewFn
    ApiGw --> ExcelFn
    Layers -.-> CoreApis
    Layers -.-> AsyncPipe
    Layers -.-> AuthZone

    BatchFn --> BatchesDDB
    BatchFn --> InvoicesDDB
    BatchFn --> DocsS3
    BatchFn -->|"StartExecution"| SFN

    SFN -->|"Map waitForTaskToken"| StarterFn
    StarterFn --> Textract
    StarterFn -->|"Silent Fallback"| Bedrock
    StarterFn -->|"Silent Fallback"| Groq
    StarterFn --> JobsDDB
    Textract -->|"Completion Event"| SNS
    SNS --> SQS
    SQS --> CompFn
    CompFn --> Textract
    CompFn --> Bedrock
    CompFn --> Groq
    CompFn --> InvoicesDDB
    CompFn -->|"SendTaskSuccess"| SFN
    SFN --> FinalizerFn
    FinalizerFn --> BatchesDDB
    FinalizerFn --> InvoicesDDB

    ReviewFn --> BatchesDDB
    ReviewFn --> InvoicesDDB
    ExcelFn --> BatchesDDB
    ExcelFn --> InvoicesDDB
    ExcelFn --> DocsS3

    CoreApis -.-> CW
    AsyncPipe -.-> CW
    SQS -.->|"Max Receive 3"| CW
```
