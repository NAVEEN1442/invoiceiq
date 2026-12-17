"""Unit tests for Indian GSTIN parsing, checksum, state code, and PAN validation."""

from domains.gst import (
    compute_gstin_checksum,
    extract_gstins_from_text,
    resolve_state_code,
    validate_gstin,
)


def test_valid_gstin_checksum_and_metadata() -> None:
    prefix = "29AABCK4321L1Z"
    gstin = prefix + compute_gstin_checksum(prefix)
    res = validate_gstin(gstin)

    assert res.is_valid is True
    assert res.format_valid is True
    assert res.state_code_valid is True
    assert res.pan_valid is True
    assert res.checksum_valid is True
    assert res.state_code == "29"
    assert res.state_name == "Karnataka"
    assert res.pan == "AABCK4321L"
    assert res.errors == ()


def test_invalid_gstin_checksum_preserves_raw() -> None:
    res = validate_gstin("08abcde1234f1z9")

    assert res.is_valid is False
    assert res.format_valid is True
    assert res.checksum_valid is False
    assert res.raw_value == "08abcde1234f1z9"
    assert res.normalized == "08ABCDE1234F1Z9"
    assert any("checksum" in err.lower() for err in res.errors)


def test_invalid_state_code_and_pan() -> None:
    res = validate_gstin("90123456789A1Z0")

    assert res.is_valid is False
    assert res.state_code_valid is False
    assert res.pan_valid is False


def test_extract_gstins_assigns_vendor_and_buyer_roles() -> None:
    vendor_g = "27AABCS8123D1Z" + compute_gstin_checksum("27AABCS8123D1Z")
    buyer_g = "33AABCC7712K1Z" + compute_gstin_checksum("33AABCC7712K1Z")
    text = f"""
    Vendor Name: Sahyadri Precision Tools Ltd
    Vendor GSTIN: {vendor_g}
    Bill To: Coromandel Motors Pvt Ltd
    Buyer GSTIN: {buyer_g}
    """
    matches = extract_gstins_from_text(text)
    roles = {m.value: m.role for m in matches}
    assert roles[vendor_g] == "vendor"
    assert roles[buyer_g] == "buyer"


def test_resolve_state_code() -> None:
    assert resolve_state_code("29 - Karnataka") == "29"
    assert resolve_state_code("Maharashtra") == "27"
    assert resolve_state_code("Unknown State") is None
