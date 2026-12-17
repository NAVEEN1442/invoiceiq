# InvoiceIQ Architecture & Flow Diagrams

Visual guide to the complete **InvoiceIQ** serverless AWS platform, security architecture, OCR processing workflow, clean backend layering, and CI/CD delivery pipeline.

| Diagram | Focus Area | Link |
| :--- | :--- | :--- |
| **01. System Architecture** | Single-origin CloudFront, HTTP API, 8 isolated Lambdas, Layers, DynamoDB, S3, Monitoring | [01-system-architecture.md](01-system-architecture.md) |
| **02. Enterprise BFF Cookie Auth** | Confidential Cognito client, `SessionsTable`, `__Host-` `HttpOnly` cookies, CSRF, server-side refresh | [02-auth-bff-cookie-flow.md](02-auth-bff-cookie-flow.md) |
| **03. Invoice OCR & Review Pipeline** | Presigned upload, Step Functions `.waitForTaskToken`, `Textract -> Bedrock -> Groq`, GST review & Excel | [03-invoice-ocr-and-review-pipeline.md](03-invoice-ocr-and-review-pipeline.md) |
| **04. Clean Architecture & Lambda Packaging** | `domains` vs `infra` vs isolated `services/`, `SharedCodeLayer`, `DependenciesLayer` | [04-clean-architecture-and-lambda-packaging.md](04-clean-architecture-and-lambda-packaging.md) |
| **05. Dual-Remote Git & Azure CI/CD** | Dual push (Azure Repos + GitHub), parallel CI, standalone AWS/SAM deploy, CloudFront invalidation | [05-cicd-azure-github-pipeline.md](05-cicd-azure-github-pipeline.md) |
| **06. 5-Invoice Batch Function Flow** | Step-by-step Python/frontend function trace & state effects from 5-file upload to 6-sheet Excel export | [06-batch-5-invoices-function-flow.md](06-batch-5-invoices-function-flow.md) |
| **07. 5-Invoice Batch AWS Service Map** | Same 5-invoice flow annotated with every AWS resource (CloudFront, API GW, SFN, Textract, Bedrock, SNS/SQS, DDB, S3) | [07-batch-5-invoices-aws-architecture-flow.md](07-batch-5-invoices-aws-architecture-flow.md) |

## End-to-End Overview SVG

![InvoiceIQ Architecture Overview](mermaid-diagram.svg)
