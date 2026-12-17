# 04 — Backend Clean Architecture & Isolated SAM Lambda Packaging

Each Lambda ships **only** its own tiny handler package (`backend/services/<svc>/`), while shared business logic (`domains/`) and AWS/security/HTTP adapters (`infra/`) live in `SharedCodeLayer` (`/opt/python/`). Architecture tests enforce that `domains/` never imports `boto3` or `infra`.

```mermaid
flowchart TB
    subgraph Services["backend/services/ - Isolated Lambda Zip per Function"]
        S1["auth/authorizer/handler.py"]
        S2["auth/bff/handler.py"]
        S3["batches/manager/handler.py"]
        S4["invoices/starter/handler.py"]
        S5["extraction/textract_completion/handler.py"]
        S6["review/manager/handler.py"]
        S7["reporting/excel_generator/handler.py"]
        S8["local_api/app.py - FastAPI Dev Server"]
    end

    subgraph SharedLayer["AWS SharedCodeLayer (/opt/python/ from backend/core/)"]
        subgraph Infra["infra/ - Adapters & Runtime Plumbing"]
            I_HTTP["http/apigw.py - Claims & JSON Responses"]
            I_SEC["security/session.py - Cookies, CSRF, Secret Hash"]
            I_AWS["aws/ - DynamoDB Store, S3, Textract, Secrets, SFN"]
            I_OCR["ocr/ - Fallback Chain, Bedrock, Groq, Pipeline"]
            I_CFG["config.py - Env Settings"]
        end

        subgraph Domains["domains/ - Pure Business Logic (Zero boto3/infra)"]
            D_SCH["schemas/ - Pydantic v2 Models & Enums"]
            D_GST["gst/ - State Codes, PAN, Mod-36 Checksum"]
            D_CALC["calculations/ - GST Tax & Duplicate Rules"]
            D_REV["review/ - Optimistic Lock Corrections"]
            D_EXT["extraction/ - Textract Parser & Local Extractor"]
            D_EXP["exports/ - 6-Sheet openpyxl Generator"]
            D_ENR["enrichment/ - Privacy-Minimized Normalization"]
        end
    end

    subgraph DepsLayer["AWS DependenciesLayer"]
        Deps["Pinned Wheels: pydantic, openpyxl, groq, pypdf, python-dateutil"]
    end

    Guard["backend/tests/architecture/test_layer_boundaries.py"]

    Services --> Infra
    Services --> Domains
    Infra --> Domains
    SharedLayer -.-> DepsLayer
    Guard -.->|"AST check: Zero boto3/infra inside domains"| Domains
```
