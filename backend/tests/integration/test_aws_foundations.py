"""Tests for SAM template, Step Functions ASL, DynamoBatchStore, and all 5 AWS Lambda handlers."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import yaml
from botocore.exceptions import ClientError
from domains.gst import compute_gstin_checksum
from domains.review import VersionConflictError
from domains.schemas import BatchRecord, ExportJobRecord, InvoiceRecord
from infra.aws.storage.dynamo_store import DynamoBatchStore, _to_dynamo_value
from services.batches.manager.handler import lambda_handler as batch_handler
from services.extraction.textract_completion.handler import lambda_handler as completion_handler
from services.invoices.starter.handler import lambda_handler as starter_handler
from services.reporting.excel_generator.handler import lambda_handler as excel_handler
from services.review.manager.handler import lambda_handler as review_handler


def _valid_gstin(prefix14: str) -> str:
    return prefix14 + compute_gstin_checksum(prefix14)


class _InMemoryDynamoStore:
    """In-memory test double matching DynamoBatchStore contract."""

    def __init__(self, bucket: str = "invoiceiq-documents-test") -> None:
        self.documents_bucket = bucket
        self.batches: dict[tuple[str, str], BatchRecord] = {}
        self.invoices: dict[tuple[str, str], InvoiceRecord] = {}
        self.exports: dict[tuple[str, str], ExportJobRecord] = {}
        self.jobs: dict[str, dict[str, Any]] = {}
        self.s3_objects: dict[str, bytes] = {}

    def create_batch(self, batch: BatchRecord) -> BatchRecord:
        self.batches[(batch.tenant_id, batch.batch_id)] = batch.model_copy(deep=True)
        return batch

    def save_batch(self, batch: BatchRecord) -> BatchRecord:
        self.batches[(batch.tenant_id, batch.batch_id)] = batch.model_copy(deep=True)
        return batch

    def get_batch(self, tenant_id: str, batch_id: str) -> BatchRecord | None:
        b = self.batches.get((tenant_id, batch_id))
        return b.model_copy(deep=True) if b else None

    def list_batches(self, tenant_id: str) -> list[BatchRecord]:
        return [b.model_copy(deep=True) for (t, _), b in self.batches.items() if t == tenant_id]

    def increment_batch_counters(
        self, tenant_id: str, batch_id: str, *, completed_delta: int = 0, failed_delta: int = 0, review_required_delta: int = 0
    ) -> None:
        b = self.batches[(tenant_id, batch_id)]
        b.completed_files += completed_delta
        b.failed_files += failed_delta
        b.review_required += review_required_delta

    def save_invoice(self, invoice: InvoiceRecord, *, expected_version: int | None = None) -> InvoiceRecord:
        key = (invoice.batch_id, invoice.invoice_id)
        if expected_version is not None:
            existing = self.invoices.get(key)
            if not existing or existing.version != expected_version:
                raise VersionConflictError("Optimistic lock mismatch")
        self.invoices[key] = invoice.model_copy(deep=True)
        return invoice

    def list_invoices(self, batch_id: str) -> list[InvoiceRecord]:
        return [inv.model_copy(deep=True) for (b, _), inv in self.invoices.items() if b == batch_id]

    def get_invoice(self, invoice_id: str, *, batch_id: str | None = None) -> InvoiceRecord | None:
        if batch_id:
            inv = self.invoices.get((batch_id, invoice_id))
            return inv.model_copy(deep=True) if inv else None
        for (_, iid), inv in self.invoices.items():
            if iid == invoice_id:
                return inv.model_copy(deep=True)
        return None

    def put_textract_job(self, **kwargs: Any) -> None:
        self.jobs[kwargs["textract_job_id"]] = {**kwargs, "status": "IN_PROGRESS"}

    def claim_textract_job(self, textract_job_id: str, new_status: str) -> dict[str, Any] | None:
        job = self.jobs.get(textract_job_id)
        if not job or job["status"] != "IN_PROGRESS":
            return None
        job["status"] = new_status
        return dict(job)

    def create_presigned_upload_url(self, object_key: str, content_type: str, expires_in: int = 900) -> str:
        return f"https://s3.us-east-1.amazonaws.com/{self.documents_bucket}/{object_key}?put=1"

    def create_presigned_download_url(self, object_key: str, expires_in: int = 900) -> str:
        return f"https://s3.us-east-1.amazonaws.com/{self.documents_bucket}/{object_key}?get=1"

    def put_json_object(self, object_key: str, payload: dict[str, Any]) -> None:
        self.s3_objects[object_key] = json.dumps(payload).encode("utf-8")

    def upload_file(self, local_path: Path, object_key: str, content_type: str) -> None:
        self.s3_objects[object_key] = local_path.read_bytes()

    def get_object_bytes(self, object_key: str) -> bytes:
        return self.s3_objects.get(object_key, b"")

    def save_export(self, tenant_id: str, export_job: ExportJobRecord) -> ExportJobRecord:
        self.exports[(tenant_id, export_job.export_id)] = export_job.model_copy(deep=True)
        return export_job

    def list_exports(self, tenant_id: str, batch_id: str) -> list[ExportJobRecord]:
        return [
            e.model_copy(deep=True)
            for (t, _), e in self.exports.items()
            if t == tenant_id and e.batch_id == batch_id
        ]

    def get_export(self, tenant_id: str, export_id: str, *, batch_id: str | None = None) -> ExportJobRecord | None:
        job = self.exports.get((tenant_id, export_id))
        return job.model_copy(deep=True) if job else None


def test_sam_template_and_asl_structure() -> None:
    class SamLoader(yaml.SafeLoader):
        pass

    for tag in ("!Ref", "!Sub", "!GetAtt", "!Not", "!Equals", "!If"):
        SamLoader.add_constructor(
            tag,
            lambda loader, node, t=tag: (
                f"{t}:{loader.construct_scalar(node) if isinstance(node, yaml.ScalarNode) else loader.construct_sequence(node)}"
            ),
        )

    template = yaml.load(Path("infrastructure/template.yaml").read_text(encoding="utf-8"), Loader=SamLoader)
    resources = template["Resources"]

    assert resources["DocumentsBucket"]["Properties"]["PublicAccessBlockConfiguration"]["BlockPublicAcls"] is True
    assert resources["FrontendBucket"]["Properties"]["PublicAccessBlockConfiguration"]["BlockPublicAcls"] is True
    assert resources["BatchesTable"]["Properties"]["BillingMode"] == "PAY_PER_REQUEST"
    assert resources["TextractJobsTable"]["Properties"]["TimeToLiveSpecification"]["Enabled"] is True

    # CloudFront OAC, Security Response Headers & private S3 bucket policy assertions
    oac = resources["FrontendOriginAccessControl"]["Properties"]["OriginAccessControlConfig"]
    assert oac["OriginAccessControlOriginType"] == "s3"
    assert oac["SigningBehavior"] == "always"
    assert "FrontendResponseHeadersPolicy" in resources
    dist_cfg = resources["FrontendDistribution"]["Properties"]["DistributionConfig"]
    assert dist_cfg["DefaultCacheBehavior"]["ViewerProtocolPolicy"] == "redirect-to-https"
    assert "ResponseHeadersPolicyId" in dist_cfg["DefaultCacheBehavior"]
    behavior_paths = {b["PathPattern"]: b for b in dist_cfg.get("CacheBehaviors", [])}
    assert "/api/*" in behavior_paths
    assert "/auth/*" in behavior_paths
    assert "SessionsTable" in resources
    assert resources["SessionsTable"]["Properties"]["SSESpecification"]["SSEEnabled"] is True
    assert resources["SessionsTable"]["Properties"]["TimeToLiveSpecification"]["Enabled"] is True
    assert resources["UserPoolBffClient"]["Properties"]["GenerateSecret"] is True
    assert resources["UserPoolBffClient"]["Properties"]["EnableTokenRevocation"] is True
    session_auth = resources["InvoiceIQHttpApi"]["Properties"]["Auth"]["Authorizers"]["SessionCookieAuthorizer"]
    assert session_auth["EnableFunctionDefaultPermissions"] is True
    policy_stmt = resources["FrontendBucketPolicy"]["Properties"]["PolicyDocument"]["Statement"][0]
    assert policy_stmt["Principal"]["Service"] == "cloudfront.amazonaws.com"
    assert "AWS:SourceArn" in policy_stmt["Condition"]["StringEquals"]

    # Verify auto fallback default (textract,bedrock,groq) & Cognito Hosted UI domain
    assert template["Parameters"]["OcrProvider"]["Default"] == "auto"
    assert template["Parameters"]["OcrFallbackOrder"]["Default"] == "textract,bedrock,groq"
    assert "UserPoolDomain" in resources
    assert "CognitoHostedUiDomain" in template["Outputs"]

    # Verify new source & export routes exist in SAM template
    bm_events = resources["BatchManagerFunction"]["Properties"]["Events"]
    eg_events = resources["ExcelGeneratorFunction"]["Properties"]["Events"]
    assert "GetInvoiceSource" in bm_events
    assert "ListBatchExports" in eg_events
    assert "DependenciesLayer" in resources
    assert "SharedCodeLayer" in resources
    assert resources["SharedCodeLayer"]["Properties"]["ContentUri"] == "../backend/core/"
    assert Path("infrastructure/layers/deps/requirements.txt").exists()
    assert Path("backend/core/.samignore").exists()

    # CloudWatch observability assertions
    assert resources["TextractDLQAlarm"]["Type"] == "AWS::CloudWatch::Alarm"
    assert resources["InvoiceIQDashboard"]["Type"] == "AWS::CloudWatch::Dashboard"
    assert resources["BatchManagerLogGroup"]["Properties"]["RetentionInDays"] == 30

    # GitHub Actions workflows parse as valid YAML
    ci_yaml = yaml.safe_load(Path(".github/workflows/ci.yml").read_text(encoding="utf-8"))
    deploy_yaml = yaml.safe_load(Path(".github/workflows/deploy.yml").read_text(encoding="utf-8"))
    assert "backend-tests" in ci_yaml["jobs"]
    assert "frontend-build" in ci_yaml["jobs"]
    assert "deploy" in deploy_yaml["jobs"]

    # Verify every SAM Lambda uses an isolated CodeUri and imports cleanly against backend/core + service dir
    import importlib.util
    import sys

    core_dir = str(Path("backend/core").resolve())
    backend_dir = str(Path("backend").resolve())
    for p in (core_dir, backend_dir):
        if p not in sys.path:
            sys.path.insert(0, p)

    for name in (
        "SessionAuthorizerFunction",
        "AuthBffFunction",
        "BatchManagerFunction",
        "BatchFinalizerFunction",
        "InvoiceStarterFunction",
        "TextractCompletionFunction",
        "ReviewManagerFunction",
        "ExcelGeneratorFunction",
    ):
        props = resources[name]["Properties"]
        handler_path = props["Handler"]
        code_uri = props["CodeUri"]
        assert code_uri.startswith("../backend/services/")
        assert code_uri != "../backend/"
        mod_file, fn_name = handler_path.rsplit(".", 1)
        handler_file = (Path("infrastructure") / code_uri / f"{mod_file}.py").resolve()
        assert handler_file.exists(), f"Missing handler for {name}: {handler_file}"
        spec = importlib.util.spec_from_file_location(f"sam_check_{name}", handler_file)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        assert callable(getattr(mod, fn_name))

    asl = json.loads(Path("infrastructure/state-machine.asl.json").read_text(encoding="utf-8"))
    map_state = asl["States"]["ProcessInvoicesMap"]
    assert map_state["MaxConcurrency"] == 3
    task_state = map_state["ItemProcessor"]["States"]["StartTextractWithCallback"]
    assert task_state["Resource"] == "arn:aws:states:::lambda:invoke.waitForTaskToken"


def test_dynamo_store_conversion_and_optimistic_lock() -> None:
    converted = _to_dynamo_value({"amount": 123.45, "nested": [{"x": 1.5}]})
    assert str(converted["amount"]) == "123.45"
    assert str(converted["nested"][0]["x"]) == "1.5"

    mock_ddb = MagicMock()
    mock_table = MagicMock()
    mock_ddb.Table.return_value = mock_table
    mock_table.put_item.side_effect = ClientError(
        {"Error": {"Code": "ConditionalCheckFailedException", "Message": "Mismatch"}},
        "PutItem",
    )

    store = DynamoBatchStore(
        batches_table="b",
        invoices_table="i",
        textract_jobs_table="j",
        documents_bucket="bucket",
        dynamodb_resource=mock_ddb,
        s3_client=MagicMock(),
    )
    inv = InvoiceRecord(
        batch_id="B1",
        invoice_id="INV-1",
        source_file_key="k",
        source_filename="f.pdf",
    )
    try:
        store.save_invoice(inv, expected_version=1)
        raise AssertionError("Expected VersionConflictError")
    except VersionConflictError:
        pass


def test_end_to_end_serverless_handlers_and_idempotency(monkeypatch: Any) -> None:
    store = _InMemoryDynamoStore()
    sfn = MagicMock()
    sfn.start_execution.return_value = {"executionArn": "arn:aws:states:us-east-1:123:exec:1"}
    textract = MagicMock()
    textract.start_expense_analysis_s3.return_value = "job-abc-123"

    v_gstin = _valid_gstin("29AABCK4321L1Z")
    b_gstin = _valid_gstin("29AADCA9981M1Z")
    textract.get_all_expense_analysis.return_value = {
        "JobStatus": "SUCCEEDED",
        "ExpenseDocuments": [
            {
                "ExpenseIndex": 1,
                "SummaryFields": [
                    {"Type": {"Text": "VENDOR_NAME"}, "ValueDetection": {"Text": "Cloud Co", "Confidence": 98.0}, "PageNumber": 1},
                    {"Type": {"Text": "VENDOR_GST_NUMBER"}, "ValueDetection": {"Text": v_gstin, "Confidence": 96.0}, "PageNumber": 1},
                    {"Type": {"Text": "TAX_PAYER_ID"}, "LabelDetection": {"Text": "Buyer GSTIN"}, "ValueDetection": {"Text": b_gstin, "Confidence": 95.0}, "PageNumber": 1},
                    {"Type": {"Text": "INVOICE_RECEIPT_ID"}, "ValueDetection": {"Text": "INV-AWS-1", "Confidence": 99.0}, "PageNumber": 1},
                    {"Type": {"Text": "INVOICE_RECEIPT_DATE"}, "ValueDetection": {"Text": "14/12/2026", "Confidence": 98.0}, "PageNumber": 1},
                    {"Type": {"Text": "SUBTOTAL"}, "ValueDetection": {"Text": "10000.00", "Confidence": 99.0}, "PageNumber": 1},
                    {"Type": {"Text": "TAX"}, "LabelDetection": {"Text": "CGST"}, "ValueDetection": {"Text": "900.00", "Confidence": 99.0}, "PageNumber": 1},
                    {"Type": {"Text": "TAX"}, "LabelDetection": {"Text": "SGST"}, "ValueDetection": {"Text": "900.00", "Confidence": 99.0}, "PageNumber": 1},
                    {"Type": {"Text": "TOTAL"}, "ValueDetection": {"Text": "11800.00", "Confidence": 99.0}, "PageNumber": 1},
                ],
                "LineItemGroups": [
                    {
                        "LineItems": [
                            {
                                "LineItemExpenseFields": [
                                    {"Type": {"Text": "ITEM"}, "ValueDetection": {"Text": "Cloud Hosting", "Confidence": 98.0}, "PageNumber": 1},
                                    {"Type": {"Text": "OTHER"}, "LabelDetection": {"Text": "HSN/SAC"}, "ValueDetection": {"Text": "998315", "Confidence": 97.0}, "PageNumber": 1},
                                    {"Type": {"Text": "QUANTITY"}, "ValueDetection": {"Text": "1", "Confidence": 99.0}, "PageNumber": 1},
                                    {"Type": {"Text": "UNIT_PRICE"}, "ValueDetection": {"Text": "10000.00", "Confidence": 99.0}, "PageNumber": 1},
                                    {"Type": {"Text": "OTHER"}, "LabelDetection": {"Text": "CGST"}, "ValueDetection": {"Text": "900.00", "Confidence": 99.0}, "PageNumber": 1},
                                    {"Type": {"Text": "OTHER"}, "LabelDetection": {"Text": "SGST"}, "ValueDetection": {"Text": "900.00", "Confidence": 99.0}, "PageNumber": 1},
                                    {"Type": {"Text": "PRICE"}, "ValueDetection": {"Text": "11800.00", "Confidence": 99.0}, "PageNumber": 1},
                                ]
                            }
                        ]
                    }
                ],
            }
        ],
    }

    monkeypatch.setenv("STATE_MACHINE_ARN", "arn:aws:states:us-east-1:123:stateMachine:iq")
    monkeypatch.setenv("OCR_PROVIDER", "textract")
    jwt_ctx = {"authorizer": {"jwt": {"claims": {"sub": "user-123"}}}}

    # 1. Create batch
    res1 = batch_handler(
        {
            "requestContext": {**jwt_ctx, "http": {"method": "POST", "path": "/api/v1/batches"}},
            "body": json.dumps({"batch_id": "BATCH-AWS-1", "batch_name": "Dec AWS Batch", "expected_files": 1}),
        },
        store=store,
    )
    assert res1["statusCode"] == 201

    # 2. Request presigned upload URLs
    res2 = batch_handler(
        {
            "requestContext": {**jwt_ctx, "http": {"method": "POST", "path": "/api/v1/batches/BATCH-AWS-1/uploads"}},
            "pathParameters": {"batchId": "BATCH-AWS-1"},
            "body": json.dumps({"files": [{"filename": "inv1.pdf", "content_type": "application/pdf", "size_bytes": 120000}]}),
        },
        store=store,
    )
    assert res2["statusCode"] == 200
    upload = json.loads(res2["body"])["uploads"][0]

    # 3. Complete batch -> starts Step Functions
    res3 = batch_handler(
        {
            "requestContext": {**jwt_ctx, "http": {"method": "POST", "path": "/api/v1/batches/BATCH-AWS-1/complete"}},
            "pathParameters": {"batchId": "BATCH-AWS-1"},
        },
        store=store,
        sfn_client=sfn,
    )
    assert res3["statusCode"] == 202
    sfn.start_execution.assert_called_once()

    # 4. Step Functions invokes invoice_starter with TaskToken
    starter_res = starter_handler(
        {
            "TaskToken": "tok-secret-1",
            "tenant_id": "TENANT#user-123",
            "batch_id": "BATCH-AWS-1",
            "invoice_id": upload["invoice_id"],
            "source_file_key": upload["object_key"],
            "source_filename": "inv1.pdf",
        },
        store=store,
        textract_client=textract,
    )
    assert starter_res["textract_job_id"] == "job-abc-123"

    # 5. SQS delivers Textract SNS notification TWICE (duplicate delivery test)
    sqs_event = {
        "Records": [
            {"body": json.dumps({"Message": json.dumps({"JobId": "job-abc-123", "Status": "SUCCEEDED"})})},
            {"body": json.dumps({"Message": json.dumps({"JobId": "job-abc-123", "Status": "SUCCEEDED"})})},
        ]
    }
    comp_res = completion_handler(sqs_event, store=store, textract_client=textract, sfn_client=sfn)
    assert comp_res == {"processed": 1, "skipped_duplicates": 1}
    sfn.send_task_success.assert_called_once()

    # 6. Step Functions FinalizeBatch step
    fin_res = batch_handler(
        {"action": "finalize_batch", "tenant_id": "TENANT#user-123", "batch_id": "BATCH-AWS-1"},
        store=store,
    )
    assert fin_res["status"] == "REVIEW_PENDING"

    # 7. Review Manager: stale version -> 409, valid PATCH -> 200, approve -> 200
    stale_patch = review_handler(
        {
            "requestContext": {**jwt_ctx, "http": {"method": "PATCH", "path": f"/api/v1/invoices/{upload['invoice_id']}"}},
            "pathParameters": {"invoiceId": upload["invoice_id"]},
            "body": json.dumps({"version": 99, "updates": {"vendor.name": "New Name"}}),
        },
        store=store,
    )
    assert stale_patch["statusCode"] == 409

    ok_patch = review_handler(
        {
            "requestContext": {**jwt_ctx, "http": {"method": "PATCH", "path": f"/api/v1/invoices/{upload['invoice_id']}"}},
            "pathParameters": {"invoiceId": upload["invoice_id"]},
            "body": json.dumps({"version": 1, "updates": {"vendor.name": "Cloud Co India Pvt Ltd"}}),
        },
        store=store,
    )
    assert ok_patch["statusCode"] == 200
    assert json.loads(ok_patch["body"])["version"] == 2

    # 8. Excel Generator Lambda creates Draft workbook, lists exports, and returns presigned URLs
    exp_res = excel_handler(
        {
            "requestContext": {**jwt_ctx, "http": {"method": "POST", "path": "/api/v1/batches/BATCH-AWS-1/exports"}},
            "pathParameters": {"batchId": "BATCH-AWS-1"},
        },
        store=store,
    )
    assert exp_res["statusCode"] == 202
    exp_body = json.loads(exp_res["body"])
    assert exp_body["file_path"] in store.s3_objects
    assert "get=1" in exp_body["download_url"]

    list_exp_res = excel_handler(
        {
            "requestContext": {**jwt_ctx, "http": {"method": "GET", "path": "/api/v1/batches/BATCH-AWS-1/exports"}},
            "pathParameters": {"batchId": "BATCH-AWS-1"},
        },
        store=store,
    )
    assert list_exp_res["statusCode"] == 200
    assert len(json.loads(list_exp_res["body"])) == 1

    dl_res = excel_handler(
        {
            "requestContext": {**jwt_ctx, "http": {"method": "GET", "path": f"/api/v1/exports/{exp_body['export_id']}/download"}},
            "pathParameters": {"exportId": exp_body["export_id"]},
        },
        store=store,
    )
    assert dl_res["statusCode"] == 200
    assert "get=1" in json.loads(dl_res["body"])["download_url"]

    src_res = batch_handler(
        {
            "requestContext": {**jwt_ctx, "http": {"method": "GET", "path": f"/api/v1/invoices/{upload['invoice_id']}/source"}},
            "pathParameters": {"invoiceId": upload["invoice_id"]},
        },
        store=store,
    )
    assert src_res["statusCode"] == 200
    assert "get=1" in json.loads(src_res["body"])["source_url"]

    # 9. Guardrail: damaged PDF fails in invoice_starter before calling Textract & notifies SFN
    store.s3_objects["private/TENANT#user-123/BATCH-AWS-1/uploads/bad.pdf"] = b"corrupt-pdf"
    bad_res = starter_handler(
        {
            "TaskToken": "tok-bad",
            "tenant_id": "TENANT#user-123",
            "batch_id": "BATCH-AWS-1",
            "invoice_id": upload["invoice_id"],
            "source_file_key": "private/TENANT#user-123/BATCH-AWS-1/uploads/bad.pdf",
            "source_filename": "bad.pdf",
        },
        store=store,
        textract_client=textract,
        sfn_client=sfn,
    )
    assert bad_res["status"] == "FAILED"
    assert store.get_invoice(upload["invoice_id"]).failure_reason is not None


def test_lambda_handlers_import_without_dev_only_packages() -> None:
    """All Lambda handlers must cold-start cleanly without local-only deps (pdfplumber, fitz, fastapi)."""
    backend_dir = Path(__file__).resolve().parents[2]
    core_dir = backend_dir / "core"
    script = (
        "import sys; "
        f"sys.path.insert(0, {str(core_dir)!r}); "
        "sys.modules.update({'pdfplumber': None, 'fitz': None, 'fastapi': None, 'uvicorn': None}); "
        "import services.batches.manager.handler, "
        "services.auth.bff.handler, "
        "services.auth.authorizer.handler, "
        "services.invoices.starter.handler, "
        "services.extraction.textract_completion.handler, "
        "services.review.manager.handler, "
        "services.reporting.excel_generator.handler"
    )
    res = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(backend_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"Lambda cold-start import failed: {res.stderr}"


def _make_jwt(payload: dict[str, Any]) -> str:
    import base64

    header = base64.urlsafe_b64encode(b'{"alg":"RS256"}').decode().rstrip("=")
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"{header}.{body}.sig"


class _InMemorySessionsTable:
    def __init__(self) -> None:
        self.items: dict[str, dict[str, Any]] = {}

    def put_item(self, *, Item: dict[str, Any]) -> None:
        self.items[Item["session_id"]] = dict(Item)

    def get_item(self, *, Key: dict[str, str]) -> dict[str, Any]:
        item = self.items.get(Key["session_id"])
        return {"Item": dict(item)} if item else {}

    def delete_item(self, *, Key: dict[str, str]) -> None:
        self.items.pop(Key["session_id"], None)

    def update_item(
        self,
        *,
        Key: dict[str, str],
        UpdateExpression: str,
        ExpressionAttributeValues: dict[str, Any],
    ) -> None:
        item = self.items[Key["session_id"]]
        mapping = {
            ":id": "id_token",
            ":acc": "access_token",
            ":ref": "refresh_token",
            ":texp": "token_expires_at",
            ":now": "last_seen_at",
            ":idle": "idle_expires_at",
        }
        for placeholder, attr in mapping.items():
            if placeholder in ExpressionAttributeValues:
                item[attr] = ExpressionAttributeValues[placeholder]


def test_bff_httponly_cookie_session_csrf_and_refresh(monkeypatch: Any) -> None:
    from infra.http.apigw import get_tenant_id
    from infra.security.session import hash_session_id
    from services.auth.authorizer.handler import lambda_handler as authorizer_handler
    from services.auth.bff.handler import lambda_handler as auth_handler

    monkeypatch.setenv("COGNITO_CLIENT_ID", "bff-client-123")
    monkeypatch.setenv("ENVIRONMENT", "dev")

    sessions = _InMemorySessionsTable()
    now_box = [1_700_000_000]
    cognito = MagicMock()

    id_tok_1 = _make_jwt(
        {
            "sub": "user-sub-1",
            "email": "exec@company.in",
            "custom:tenant_id": "TENANT_CORP",
            "exp": now_box[0] + 3600,
        }
    )
    id_tok_2 = _make_jwt(
        {
            "sub": "user-sub-1",
            "email": "exec@company.in",
            "custom:tenant_id": "TENANT_CORP",
            "exp": now_box[0] + 7200,
        }
    )

    # 1. Challenge flow: temporary password -> NEW_PASSWORD_REQUIRED -> permanent password
    cognito.initiate_auth.return_value = {
        "ChallengeName": "NEW_PASSWORD_REQUIRED",
        "Session": "cognito-temp-session",
    }
    cognito.respond_to_auth_challenge.return_value = {
        "AuthenticationResult": {
            "IdToken": id_tok_1,
            "AccessToken": "acc-1",
            "RefreshToken": "ref-1",
        }
    }

    login_challenge = auth_handler(
        {
            "requestContext": {"http": {"method": "POST", "path": "/auth/login"}},
            "headers": {"x-forwarded-proto": "https"},
            "body": json.dumps({"email": "exec@company.in", "password": "TempPassword1!"}),
        },
        sessions_table=sessions,
        cognito_client=cognito,
        client_secret="top-secret",
        now_fn=lambda: now_box[0],
    )
    assert login_challenge["statusCode"] == 200
    chal_body = json.loads(login_challenge["body"])
    assert chal_body["status"] == "NEW_PASSWORD_REQUIRED"
    assert "cookies" not in login_challenge

    new_pw_res = auth_handler(
        {
            "requestContext": {"http": {"method": "POST", "path": "/auth/new-password"}},
            "headers": {"x-forwarded-proto": "https"},
            "body": json.dumps({"challenge_id": chal_body["challenge_id"], "new_password": "StrongPassword#99"}),
        },
        sessions_table=sessions,
        cognito_client=cognito,
        client_secret="top-secret",
        now_fn=lambda: now_box[0],
    )
    assert new_pw_res["statusCode"] == 200
    auth_body = json.loads(new_pw_res["body"])
    assert auth_body["signed_in"] is True
    assert "IdToken" not in new_pw_res["body"]
    assert "RefreshToken" not in new_pw_res["body"]

    # Cookie must use __Host- prefix, HttpOnly, Secure, SameSite=Lax, Path=/ and DynamoDB stores SHA-256 hash
    cookies = new_pw_res["cookies"]
    sid_cookie = next(c for c in cookies if c.startswith("__Host-invoiceiq_sid="))
    assert "HttpOnly;" in sid_cookie
    assert "Secure;" in sid_cookie
    assert "SameSite=Lax;" in sid_cookie
    assert "Path=/;" in sid_cookie
    raw_sid = sid_cookie.split("=", 1)[1].split(";", 1)[0]
    assert raw_sid not in sessions.items
    assert hash_session_id(raw_sid) in sessions.items

    cookie_pair = f"__Host-invoiceiq_sid={raw_sid}"
    csrf_token = auth_body["csrf_token"]

    # 2. Authorizer allows safe GET with cookie and injects Lambda claims context
    get_auth = authorizer_handler(
        {
            "cookies": [cookie_pair],
            "requestContext": {"http": {"method": "GET", "path": "/api/v1/batches"}},
        },
        sessions_table=sessions,
        cognito_client=cognito,
        client_secret="top-secret",
        now_fn=lambda: now_box[0],
    )
    assert get_auth["isAuthorized"] is True
    assert get_auth["context"]["custom:tenant_id"] == "TENANT_CORP"
    assert get_tenant_id({"requestContext": {"authorizer": {"lambda": get_auth["context"]}}}) == "TENANT#TENANT_CORP"

    # 3. Authorizer blocks mutating POST without/wrong X-CSRF-Token, allows with matching token
    no_csrf = authorizer_handler(
        {
            "cookies": [cookie_pair],
            "requestContext": {"http": {"method": "POST", "path": "/api/v1/batches"}},
        },
        sessions_table=sessions,
        cognito_client=cognito,
        client_secret="top-secret",
        now_fn=lambda: now_box[0],
    )
    assert no_csrf["isAuthorized"] is False

    with_csrf = authorizer_handler(
        {
            "cookies": [cookie_pair],
            "headers": {"X-CSRF-Token": csrf_token},
            "requestContext": {"http": {"method": "POST", "path": "/api/v1/batches"}},
        },
        sessions_table=sessions,
        cognito_client=cognito,
        client_secret="top-secret",
        now_fn=lambda: now_box[0],
    )
    assert with_csrf["isAuthorized"] is True

    # 4. Transparent server-side Cognito token refresh when ID token nears expiry
    now_box[0] += 3580  # within 60s skew of initial 3600s exp
    cognito.initiate_auth.return_value = {
        "AuthenticationResult": {
            "IdToken": id_tok_2,
            "AccessToken": "acc-2",
            "RefreshToken": "ref-2",
        }
    }
    refreshed_auth = authorizer_handler(
        {
            "cookies": [cookie_pair],
            "requestContext": {"http": {"method": "GET", "path": "/api/v1/batches"}},
        },
        sessions_table=sessions,
        cognito_client=cognito,
        client_secret="top-secret",
        now_fn=lambda: now_box[0],
    )
    assert refreshed_auth["isAuthorized"] is True
    assert sessions.items[hash_session_id(raw_sid)]["refresh_token"] == "ref-2"

    # 5. Logout verifies CSRF, revokes Cognito token, deletes session, and expires cookies
    bad_logout = auth_handler(
        {
            "cookies": [cookie_pair],
            "requestContext": {"http": {"method": "POST", "path": "/auth/logout"}},
            "headers": {"x-forwarded-proto": "https"},
        },
        sessions_table=sessions,
        cognito_client=cognito,
        client_secret="top-secret",
        now_fn=lambda: now_box[0],
    )
    assert bad_logout["statusCode"] == 403

    good_logout = auth_handler(
        {
            "cookies": [cookie_pair],
            "requestContext": {"http": {"method": "POST", "path": "/auth/logout"}},
            "headers": {"x-forwarded-proto": "https", "x-csrf-token": csrf_token},
        },
        sessions_table=sessions,
        cognito_client=cognito,
        client_secret="top-secret",
        now_fn=lambda: now_box[0],
    )
    assert good_logout["statusCode"] == 200
    assert hash_session_id(raw_sid) not in sessions.items
    assert cognito.revoke_token.called
    assert any("Max-Age=0" in c for c in good_logout["cookies"])
