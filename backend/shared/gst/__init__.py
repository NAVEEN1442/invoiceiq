"""Indian GSTIN validation, state code mapping, PAN extraction, and label-aware parsing."""

from __future__ import annotations

import re
from dataclasses import dataclass

# Official GST State / UT codes
GST_STATE_CODES: dict[str, str] = {
    "01": "Jammu & Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "25": "Daman & Diu",
    "26": "Dadra & Nagar Haveli and Daman & Diu",
    "27": "Maharashtra",
    "28": "Andhra Pradesh (Old)",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman & Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
    "97": "Other Territory",
    "99": "Centre Jurisdiction",
}

GSTIN_STRICT_REGEX = re.compile(
    r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$"
)
PAN_REGEX = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]{1}$")
# Candidate pattern near GSTIN labels (allows catching malformed GSTINs while preserving raw value)
GSTIN_CANDIDATE_REGEX = re.compile(r"\b([0-9]{2}[A-Z0-9]{13})\b", re.IGNORECASE)
GSTIN_LABELED_REGEX = re.compile(
    r"(?:GSTIN(?:\s*/\s*UIN)?|GST\s*No\.?|GST\s*IN)\s*[:\-]?\s*([A-Z0-9]{10,18})",
    re.IGNORECASE,
)

_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

VENDOR_HINTS = ("vendor", "supplier", "seller", "from", "billed by", "issued by", "tax invoice")
BUYER_HINTS = ("buyer", "recipient", "customer", "bill to", "billed to", "ship to", "sold to", "consignee")


@dataclass(frozen=True)
class GSTINValidationResult:
    """Result of format, state code, PAN, and checksum validation for a GSTIN.

    Note: Passing all checks proves syntactic and checksum validity only; it does not
    verify active registration status on the GSTN portal.
    """

    raw_value: str
    normalized: str
    is_valid: bool
    format_valid: bool
    state_code_valid: bool
    pan_valid: bool
    checksum_valid: bool
    state_code: str | None
    state_name: str | None
    pan: str | None
    errors: tuple[str, ...]


def compute_gstin_checksum(prefix14: str) -> str:
    """Compute the 15th check digit for a 14-character GSTIN prefix using mod-36."""
    cleaned = prefix14.strip().upper()
    if len(cleaned) != 14:
        raise ValueError(f"Expected 14-char GSTIN prefix, got {len(cleaned)}")

    total = 0
    for idx, ch in enumerate(cleaned):
        code_point = _CHARSET.find(ch)
        if code_point == -1:
            raise ValueError(f"Invalid GSTIN character {ch!r} at position {idx + 1}")
        factor = 2 if idx % 2 == 1 else 1
        product = code_point * factor
        quotient, remainder = divmod(product, 36)
        total += quotient + remainder

    check_code_point = (36 - (total % 36)) % 36
    return _CHARSET[check_code_point]


def validate_gstin(gstin: str | None) -> GSTINValidationResult:
    """Validate Indian GSTIN structure, state code, embedded PAN, and mod-36 checksum."""
    raw = gstin or ""
    normalized = re.sub(r"\s+", "", raw).upper()
    errors: list[str] = []

    if not normalized:
        return GSTINValidationResult(
            raw_value=raw,
            normalized="",
            is_valid=False,
            format_valid=False,
            state_code_valid=False,
            pan_valid=False,
            checksum_valid=False,
            state_code=None,
            state_name=None,
            pan=None,
            errors=("GSTIN is missing",),
        )

    format_valid = bool(GSTIN_STRICT_REGEX.match(normalized))
    if not format_valid:
        errors.append(
            f"GSTIN '{normalized}' does not match 15-character format [2-digit state][10-char PAN][1-char entity][Z][1-char check]"
        )

    state_code = normalized[:2] if len(normalized) >= 2 else None
    state_name = GST_STATE_CODES.get(state_code) if state_code else None
    state_code_valid = state_name is not None
    if state_code and not state_code_valid:
        errors.append(f"Unknown GST state code '{state_code}'")

    pan = normalized[2:12] if len(normalized) >= 12 else None
    pan_valid = bool(pan and PAN_REGEX.match(pan))
    if pan and not pan_valid:
        errors.append(f"Embedded PAN '{pan}' is invalid")

    checksum_valid = False
    if len(normalized) == 15 and all(ch in _CHARSET for ch in normalized):
        try:
            expected_check = compute_gstin_checksum(normalized[:14])
            checksum_valid = normalized[14] == expected_check
            if not checksum_valid:
                errors.append(
                    f"GSTIN checksum mismatch (expected '{expected_check}', got '{normalized[14]}')"
                )
        except ValueError as exc:
            errors.append(str(exc))
    else:
        errors.append("GSTIN length/characters prevent checksum verification")

    is_valid = format_valid and state_code_valid and pan_valid and checksum_valid
    return GSTINValidationResult(
        raw_value=raw,
        normalized=normalized,
        is_valid=is_valid,
        format_valid=format_valid,
        state_code_valid=state_code_valid,
        pan_valid=pan_valid,
        checksum_valid=checksum_valid,
        state_code=state_code,
        state_name=state_name,
        pan=pan,
        errors=tuple(errors),
    )


def resolve_state_code(state_text: str | None) -> str | None:
    """Resolve a state name or numeric code string to a 2-digit GST state code."""
    if not state_text:
        return None
    cleaned = state_text.strip()
    code_match = re.search(r"\b(\d{2})\b", cleaned)
    if code_match and code_match.group(1) in GST_STATE_CODES:
        return code_match.group(1)
    lowered = cleaned.lower()
    for code, name in GST_STATE_CODES.items():
        if name.lower() in lowered or lowered in name.lower():
            return code
    return None


@dataclass(frozen=True)
class ExtractedGSTINMatch:
    """A GSTIN candidate extracted from text with inferred party role."""

    value: str
    role: str  # 'vendor', 'buyer', or 'unknown'
    context: str


def extract_gstins_from_text(text: str) -> list[ExtractedGSTINMatch]:
    """Extract GSTIN candidates from invoice text and assign vendor/buyer roles from context."""
    matches: list[ExtractedGSTINMatch] = []
    seen_positions: set[tuple[str, str]] = set()
    lines = text.splitlines()

    for idx, line in enumerate(lines):
        window_start = max(0, idx - 4)
        context_block = "\n".join(lines[window_start : idx + 1])
        context_lower = context_block.lower()

        candidates: list[str] = []
        for m in GSTIN_LABELED_REGEX.finditer(line):
            candidates.append(m.group(1).upper())
        for m in GSTIN_CANDIDATE_REGEX.finditer(line):
            cand = m.group(1).upper()
            if cand not in candidates:
                candidates.append(cand)

        for cand in candidates:
            role = "unknown"
            # Check buyer hints first if closer to current line, otherwise vendor hints
            buyer_score = max((context_lower.rfind(h) for h in BUYER_HINTS), default=-1)
            vendor_score = max((context_lower.rfind(h) for h in VENDOR_HINTS), default=-1)
            if buyer_score > vendor_score:
                role = "buyer"
            elif vendor_score > buyer_score:
                role = "vendor"

            key = (cand, role)
            if key not in seen_positions:
                seen_positions.add(key)
                matches.append(ExtractedGSTINMatch(value=cand, role=role, context=line.strip()))

    return matches
