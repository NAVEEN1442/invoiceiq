"""Utility helpers for dates, decimals, and text normalization."""

from __future__ import annotations

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from dateutil import parser as dateutil_parser

TWO_PLACES = Decimal("0.01")


def to_decimal(value: object, default: Decimal = Decimal("0.00")) -> Decimal:
    """Convert raw numeric/currency string to Decimal safely."""
    if value is None or value == "":
        return default
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    if isinstance(value, str):
        cleaned = (
            value.strip()
            .replace(",", "")
            .replace("₹", "")
            .replace("INR", "")
            .replace("Rs.", "")
            .replace("Rs", "")
            .strip()
        )
        if not cleaned:
            return default
        # Handle parentheses negative format like (100.00)
        if cleaned.startswith("(") and cleaned.endswith(")"):
            cleaned = "-" + cleaned[1:-1].strip()
        try:
            return Decimal(cleaned)
        except InvalidOperation:
            return default
    return default


def money(value: object) -> Decimal:
    """Round a numeric value to 2 decimal places using half-up rounding."""
    return to_decimal(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def parse_indian_date(raw: str | None) -> date | None:
    """Parse common Indian invoice date formats (DD/MM/YYYY, DD-MMM-YYYY, YYYY-MM-DD)."""
    if not raw:
        return None
    text = raw.strip()
    if not text:
        return None
    # ISO YYYY-MM-DD should always be parsed year-first
    if re.match(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}$", text):
        try:
            return dateutil_parser.parse(text, yearfirst=True, dayfirst=False).date()
        except (ValueError, OverflowError):
            return None
    try:
        return dateutil_parser.parse(text, dayfirst=True).date()
    except (ValueError, OverflowError):
        return None
