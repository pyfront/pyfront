"""Tests for pyfront runtime fetch/verify and recursive client import discovery."""

from __future__ import annotations

import io
import json
import tarfile
from pathlib import Path

import pytest

from pyfront.browser_runtime.assets import (
    PYODIDE_FILE_SHA256,
    fetch_pyodide_runtime,
    resolve_pyodide_dir,
    verify_pyodide_runtime,
)
from pyfront.browser_runtime.boundary import (
    ExecutionBoundaryError,
    collect_client_bundle,
)


def test_recursive_client_import_discovery_and_isolation(tmp_path: Path) -> None:
    (tmp_path / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "pages").mkdir()
    (tmp_path / "pages" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "pages" / "home.py").write_text(
        "from ..components.card import MyCard\nimport pyfront as pf\n",
        encoding="utf-8",
    )
    (tmp_path / "components").mkdir()
    (tmp_path / "components" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "components" / "card.py").write_text(
        "import pyfront as pf\ndef MyCard(): return pf.Card()\n",
        encoding="utf-8",
    )
    # Unreferenced sibling server secrets file must NEVER be bundled into client output
    (tmp_path / "server_secrets.py").write_text(
        "API_KEY = 'super-secret-password'\n", encoding="utf-8"
    )
    entry = tmp_path / "app_client.py"
    entry.write_text("from pages.home import MyCard\n", encoding="utf-8")

    entry_mod, bundle = collect_client_bundle(entry)
    assert entry_mod == "app_client"
    assert "app_client.py" in bundle
    assert "pages/home.py" in bundle
    assert "components/card.py" in bundle
    assert "server_secrets.py" not in bundle


def test_recursive_discovery_detects_cycles_and_missing_relative_modules(tmp_path: Path) -> None:
    (tmp_path / "__init__.py").write_text("", encoding="utf-8")
    a = tmp_path / "a.py"
    b = tmp_path / "b.py"
    a.write_text("from .b import x\n", encoding="utf-8")
    b.write_text("from .a import y\n", encoding="utf-8")

    with pytest.raises(ExecutionBoundaryError, match="Circular import"):
        collect_client_bundle(a)

    c = tmp_path / "c.py"
    c.write_text("from .does_not_exist import z\n", encoding="utf-8")
    with pytest.raises(ExecutionBoundaryError, match="Missing local client module"):
        collect_client_bundle(c)


def test_fetch_pyodide_runtime_from_archive_verifies_hashes_and_rejects_tampering(
    tmp_path: Path,
) -> None:
    src_dir = resolve_pyodide_dir()
    assert src_dir is not None, "Pinned Pyodide 314.0.8 must exist in workspace for archive test"

    archive_path = tmp_path / "pyodide-314.0.8.tgz"
    with tarfile.open(archive_path, "w:gz") as tf:
        for fname in PYODIDE_FILE_SHA256:
            tf.add(src_dir / fname, arcname=f"package/{fname}")

    dest = tmp_path / "installed_runtime"
    out = fetch_pyodide_runtime(dest=dest, from_archive=archive_path)
    assert out == dest.resolve()
    ok, errs = verify_pyodide_runtime(dest)
    assert ok, errs
    manifest = json.loads((dest / ".pyfront-runtime.json").read_text(encoding="utf-8"))
    assert manifest["pyodide_version"] == "314.0.8"

    # Tampering with a file fails verification
    (dest / "pyodide.mjs").write_text("tampered!", encoding="utf-8")
    ok2, errs2 = verify_pyodide_runtime(dest)
    assert not ok2
    assert any("Hash mismatch for pyodide.mjs" in e for e in errs2)

    # Path traversal inside tar archive is rejected
    bad_tar = tmp_path / "evil.tgz"
    with tarfile.open(bad_tar, "w:gz") as tf:
        info = tarfile.TarInfo("../evil.txt")
        payload = b"pwn"
        info.size = len(payload)
        tf.addfile(info, io.BytesIO(payload))

    with pytest.raises(RuntimeError, match="Unsafe tar entry"):
        fetch_pyodide_runtime(dest=tmp_path / "d2", from_archive=bad_tar)
