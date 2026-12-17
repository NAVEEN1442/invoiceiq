"""Automated Clean Architecture boundary tests for InvoiceIQ backend."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
DOMAINS_DIR = BACKEND / "core" / "domains"
INFRA_DIR = BACKEND / "core" / "infra"


def _imported_roots(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".", 1)[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".", 1)[0])
    return roots


def test_domains_have_zero_aws_or_infra_dependencies() -> None:
    """Pure business domains must remain isolated from boto3, botocore, FastAPI, and infra."""
    forbidden = {"boto3", "botocore", "fastapi", "uvicorn", "infra", "services", "shared", "functions"}
    violations: list[str] = []

    for py_file in DOMAINS_DIR.rglob("*.py"):
        bad = sorted(_imported_roots(py_file) & forbidden)
        if bad:
            violations.append(f"{py_file.relative_to(ROOT)} imports {bad}")

    assert not violations, "Domain purity violated:\n" + "\n".join(violations)


def test_legacy_shared_and_functions_packages_removed() -> None:
    assert not (BACKEND / "shared").exists()
    assert not (BACKEND / "functions").exists()
    assert not (BACKEND / "api").exists()
    assert (INFRA_DIR / "http" / "apigw.py").exists()
    assert (INFRA_DIR / "security" / "session.py").exists()
