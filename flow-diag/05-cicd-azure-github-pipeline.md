# 05 — Dual-Remote Git Workflow & Modular Azure DevOps CI/CD

A single `git push -u origin main` updates both **Azure Repos** (triggering automated AWS deployment) and **GitHub** (for public portfolio showcase and contribution graph).

```mermaid
flowchart LR
    Dev["Developer Workstation (user.email = skumarnaveen1442@gmail.com)"]

    subgraph GitRemotes["origin Dual Push URLs"]
        AzRepo["Azure Repos - dev.azure.com/skumarnaveen1442/InvoiceIQ"]
        GHRepo["GitHub Public Repo - NAVEEN1442/invoiceiq"]
    end

    subgraph CI["Stage 1: CI Parallel Jobs (.azuredevops/pipelines/templates/)"]
        PyCI["BackendTests: uv/pip retries -> pytest (30 tests) -> ruff -> CLI smoke"]
        FeCI["FrontendBuild: npm ci -> next typegen -> tsc --noEmit -> npm run build"]
    end

    subgraph CD["Stage 2: CD DeployAWS"]
        Tools["Install Standalone AWS CLI v2 & SAM CLI Binary (No PyPI wait)"]
        Sam["sam build + sam package -> CloudFormation create/update-stack"]
        FeDeploy["Read Stack Outputs -> Build Next.js (NEXT_PUBLIC_API_URL empty) -> S3 Sync -> CloudFront /* Invalidate"]
    end

    Live["Live CloudFront App (https://d1w213g8lhfzmf.cloudfront.net/)"]

    Dev -->|"git push origin main"| AzRepo
    Dev -->|"git push origin main"| GHRepo
    AzRepo -->|"Auto Trigger"| PyCI
    AzRepo -->|"Auto Trigger"| FeCI
    PyCI --> Tools
    FeCI --> Tools
    Tools --> Sam --> FeDeploy --> Live
```
