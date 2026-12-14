"""Tests for pyfront runtime fetch/verify and recursive client import discovery."""

from __future__ import annotations

import ctypes
import hashlib
import io
import json
import sys
import tarfile
from pathlib import Path

import pytest

from pyfront.browser_runtime import assets as assets_mod
from pyfront.browser_runtime.assets import (
    PYODIDE_FILE_SHA256,
    THREE_FILE_SHA256,
    _safe_tar_extract_target,
    fetch_pyodide_runtime,
    fetch_three_runtime,
    resolve_pyodide_dir,
    verify_pyodide_runtime,
    verify_three_runtime,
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


@pytest.mark.runtime_assets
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


def test_safe_tar_extract_target_normal_malicious_and_short_paths(tmp_path: Path) -> None:
    long_dir = tmp_path / "runner admin temp" / "extracted"
    long_dir.mkdir(parents=True)

    probe_dir = long_dir
    if sys.platform == "win32":
        buf = ctypes.create_unicode_buffer(4096)
        rc = ctypes.windll.kernel32.GetShortPathNameW(str(long_dir), buf, len(buf))
        if rc > 0:
            probe_dir = Path(buf.value)

    for member in ("package/console-v2.html", "package/LICENSE", "./package/build/three.module.js"):
        res = _safe_tar_extract_target(probe_dir, member)
        assert res is not None
        rel_posix, dest_path = res
        assert rel_posix in ("console-v2.html", "LICENSE", "build/three.module.js")
        assert dest_path.is_relative_to(long_dir.resolve())

    for bad_member in (
        "/etc/passwd",
        "../evil.txt",
        "package/../../evil.txt",
        "subdir/../outside.txt",
        r"..\evil.txt",
        r"package\console-v2.html",
        "C:evil.txt",
        "bad\x00name.txt",
        "package/pyodide.mjs:Zone.Identifier",
        "package/CON",
        "package/nul.txt",
        "package/com1.js",
        "package/trailing.",
        "package/trailing ",
    ):
        with pytest.raises(RuntimeError, match="Unsafe tar entry"):
            _safe_tar_extract_target(probe_dir, bad_member)


def test_pyodide_and_three_archive_extraction_synthetic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    py_files = {
        "pyodide.mjs": b"export async function loadPyodide() {}\n",
        "pyodide.asm.wasm": b"\x00asm\x01\x00\x00\x00",
        "python_stdlib.zip": b"PK\x05\x06" + b"\x00" * 18,
    }
    py_hashes = {k: hashlib.sha256(v).hexdigest() for k, v in py_files.items()}
    monkeypatch.setattr(assets_mod, "PYODIDE_FILE_SHA256", py_hashes)
    monkeypatch.setattr(assets_mod, "_REQUIRED_PYODIDE_FILES", tuple(py_files))

    py_tgz = tmp_path / "pyodide-synth.tgz"
    with tarfile.open(py_tgz, "w:gz") as tf:
        extra_files = {
            **py_files,
            "console-v2.html": b"<html><body>Console</body></html>",
            "LICENSE": b"MPL-2.0",
        }
        for name, data in extra_files.items():
            info = tarfile.TarInfo(f"package/{name}")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))

    py_dest = tmp_path / "py_out"
    fetch_pyodide_runtime(dest=py_dest, from_archive=py_tgz, verify_tarball_sha512=False)
    ok_py, errs_py = verify_pyodide_runtime(py_dest)
    assert ok_py, errs_py
    assert (py_dest / "console-v2.html").is_file()
    assert (py_dest / "LICENSE").is_file()

    three_files = {k: f"// synthetic {k}\n".encode() for k in THREE_FILE_SHA256}
    three_hashes = {k: hashlib.sha256(v).hexdigest() for k, v in three_files.items()}
    monkeypatch.setattr(assets_mod, "THREE_FILE_SHA256", three_hashes)
    monkeypatch.setattr(assets_mod, "_REQUIRED_THREE_FILES", tuple(THREE_FILE_SHA256))

    three_tgz = tmp_path / "three-synth.tgz"
    with tarfile.open(three_tgz, "w:gz") as tf:
        for rel, data in {**three_files, "console-v2.html": b"<html/>"}.items():
            info = tarfile.TarInfo(f"package/{rel}")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))

    three_dest = tmp_path / "three_out"
    fetch_three_runtime(dest=three_dest, from_archive=three_tgz, verify_tarball_sha512=False)
    ok_3, errs_3 = verify_three_runtime(three_dest)
    assert ok_3, errs_3

    evil_three_tgz = tmp_path / "three-evil.tgz"
    with tarfile.open(evil_three_tgz, "w:gz") as tf:
        info = tarfile.TarInfo("package/../../evil.js")
        info.size = 3
        tf.addfile(info, io.BytesIO(b"bad"))
    with pytest.raises(RuntimeError, match="Unsafe tar entry"):
        fetch_three_runtime(
            dest=tmp_path / "three_bad", from_archive=evil_three_tgz, verify_tarball_sha512=False
        )
