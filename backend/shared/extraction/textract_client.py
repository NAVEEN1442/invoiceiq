"""AWS Textract boto3 client wrapper for synchronous and asynchronous Expense Analysis."""

from __future__ import annotations

from typing import Any

import boto3


class TextractClient:
    """Thin wrapper over Amazon Textract Expense Analysis APIs."""

    def __init__(self, region_name: str = "us-east-1") -> None:
        self.region_name = region_name
        self._client = boto3.client("textract", region_name=region_name)

    def analyze_expense_bytes(self, document_bytes: bytes) -> dict[str, Any]:
        """Run synchronous AnalyzeExpense on local image/single-page PDF bytes."""
        response: dict[str, Any] = self._client.analyze_expense(
            Document={"Bytes": document_bytes}
        )
        return response

    def start_expense_analysis_s3(
        self,
        bucket: str,
        object_key: str,
        *,
        sns_topic_arn: str | None = None,
        role_arn: str | None = None,
        client_request_token: str | None = None,
    ) -> str:
        """Start asynchronous StartExpenseAnalysis for multi-page S3 PDFs/images."""
        params: dict[str, Any] = {
            "DocumentLocation": {"S3Object": {"Bucket": bucket, "Name": object_key}}
        }
        if sns_topic_arn and role_arn:
            params["NotificationChannel"] = {
                "SNSTopicArn": sns_topic_arn,
                "RoleArn": role_arn,
            }
        if client_request_token:
            params["ClientRequestToken"] = client_request_token

        resp = self._client.start_expense_analysis(**params)
        return str(resp["JobId"])

    def get_all_expense_analysis(self, job_id: str) -> dict[str, Any]:
        """Fetch all paginated GetExpenseAnalysis pages following NextToken."""
        expense_documents: list[dict[str, Any]] = []
        next_token: str | None = None
        last_status = "IN_PROGRESS"
        document_metadata: dict[str, Any] = {}

        while True:
            kwargs: dict[str, Any] = {"JobId": job_id}
            if next_token:
                kwargs["NextToken"] = next_token
            page = self._client.get_expense_analysis(**kwargs)
            last_status = page.get("JobStatus", last_status)
            if page.get("DocumentMetadata"):
                document_metadata = page["DocumentMetadata"]
            expense_documents.extend(page.get("ExpenseDocuments") or [])
            next_token = page.get("NextToken")
            if not next_token:
                break

        return {
            "JobStatus": last_status,
            "DocumentMetadata": document_metadata,
            "ExpenseDocuments": expense_documents,
        }
