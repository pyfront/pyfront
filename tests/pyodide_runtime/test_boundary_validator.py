"""Tests for explicit client/server execution boundary validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from pyfront.browser_runtime.boundary import (
    ExecutionBoundaryError,
    collect_client_files,
    validate_client_source,
)


def test_allows_clean_browser_python_code() -> None:
    src = """
import json
import pyfront as pf

def home():
    c = pf.state(0)
    return pf.Page(pf.Text(lambda: f"{c.value}"))
"""
    validate_client_source(src, "clean_client.py")


@pytest.mark.parametrize(
    ("bad_src", "expected_substr"),
    [
        ("import sqlite3\n", "sqlite3"),
        ("from sqlalchemy.orm import Session\n", "sqlalchemy"),
        ("import pyfront.server\n", "pyfront.server"),
        ("from pyfront import App\n", "App"),
        ("import os\nSECRET = os.environ['KEY']\n", "os.environ"),
        ("import os\nSECRET = os.getenv('KEY')\n", "os.getenv"),
        ("@app.server\nasync def secret(): pass\n", "@app.server"),
        ("@pf.server('x')\ndef secret(): pass\n", "@pf.server"),
    ],
)
def test_rejects_server_only_imports_secrets_and_decorators(
    bad_src: str, expected_substr: str
) -> None:
    with pytest.raises(ExecutionBoundaryError) as exc:
        validate_client_source(bad_src, "bad_client.py")
    assert expected_substr in str(exc.value)


def test_rejects_custom_server_only_module_list(tmp_path: Path) -> None:
    client_py = tmp_path / "client.py"
    client_py.write_text("import my_secret_db\n", encoding="utf-8")
    with pytest.raises(ExecutionBoundaryError, match="my_secret_db"):
        collect_client_files(client_py, extra_forbidden=["my_secret_db"])
