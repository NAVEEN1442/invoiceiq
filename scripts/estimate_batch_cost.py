"""Estimate AWS variable cost for an InvoiceIQ batch against $100 promotional credits."""

from __future__ import annotations

import argparse
from decimal import Decimal

# Standard AWS us-east-1 list pricing assumptions (verify in AWS Pricing Calculator before prod)
TEXTRACT_EXPENSE_PER_PAGE_USD = Decimal("0.010")  # AnalyzeExpense / StartExpenseAnalysis
STEP_FUNCTIONS_PER_TRANSITION_USD = Decimal("0.000025")
TRANSITIONS_PER_INVOICE = 5
S3_PUT_GET_EST_PER_BATCH_USD = Decimal("0.002")


def estimate_batch_cost(invoices: int, avg_pages_per_invoice: Decimal) -> dict[str, Decimal]:
    total_pages = Decimal(invoices) * avg_pages_per_invoice
    textract_cost = total_pages * TEXTRACT_EXPENSE_PER_PAGE_USD
    sfn_cost = Decimal(invoices * TRANSITIONS_PER_INVOICE + 4) * STEP_FUNCTIONS_PER_TRANSITION_USD
    other_cost = S3_PUT_GET_EST_PER_BATCH_USD
    total = textract_cost + sfn_cost + other_cost
    return {
        "invoices": Decimal(invoices),
        "total_pages": total_pages,
        "textract_usd": textract_cost.quantize(Decimal("0.0001")),
        "step_functions_usd": sfn_cost.quantize(Decimal("0.0001")),
        "s3_ddb_lambda_est_usd": other_cost.quantize(Decimal("0.0001")),
        "total_batch_usd": total.quantize(Decimal("0.0001")),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Estimate AWS batch cost for InvoiceIQ")
    parser.add_argument("--invoices", type=int, default=50)
    parser.add_argument("--avg-pages", type=Decimal, default=Decimal("1.5"))
    args = parser.parse_args()

    res = estimate_batch_cost(args.invoices, args.avg_pages)
    print(f"Batch Size         : {res['invoices']} invoices ({res['total_pages']} pages)")
    print(f"Textract Expense   : ${res['textract_usd']}")
    print(f"Step Functions     : ${res['step_functions_usd']}")
    print(f"S3/DDB/Lambda est. : ${res['s3_ddb_lambda_est_usd']}")
    print(f"Estimated Total    : ${res['total_batch_usd']}")


if __name__ == "__main__":
    main()
