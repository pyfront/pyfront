"""Comprehensive offline unit and cross-process tests for PyFront K1.1 provisioning."""

from __future__ import annotations

import base64
import gzip
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

import pyfront as pf
from pyfront.browser_runtime import assets as assets_mod
from pyfront.browser_runtime.boundary import ExecutionBoundaryError
from pyfront.deps import (
    DependencyConfigError,
    LockfileDriftError,
    LockfileError,
    check_lockfile_freshness,
    default_package_cache_dir,
    fetch_client_packages,
    load_pyfront_toml,
    resolve_or_load_lockfile,
    write_lockfile,
)
from pyfront.deps import cache as cache_mod
from pyfront.deps import resolver as resolver_mod
from pyfront.provisioning import (
    CacheLock,
    LockAcquisitionTimeoutError,
    ProvisionMode,
    ProvisionOptions,
    ResourceState,
    check_host_dependencies,
    detect_app_features,
    detect_features_from_sources,
    format_provision_report,
    plan_provisioning,
    provision_project,
    resource_lock_path,
)


def _build_tgz_bytes(files: dict[str, bytes]) -> tuple[bytes, str]:
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz, tarfile.open(
        fileobj=gz, mode="w"
    ) as tf:
        for rel, data in files.items():
            info = tarfile.TarInfo(f"package/{rel}")
            info.size = len(data)
            info.mtime = 0
            tf.addfile(info, io.BytesIO(data))
    raw = buf.getvalue()
    sha512_b64 = base64.b64encode(hashlib.sha512(raw).digest()).decode("ascii")
    return raw, sha512_b64


def _make_synthetic_wheel_bytes(
    *, name: str = "tinyfmt", version: str = "1.2.0", tag: str = "py3-none-any"
) -> tuple[str, bytes, str]:
    dist_name = name.replace("-", "_")
    fname = f"{dist_name}-{version}-{tag}.whl"
    dist_info = f"{dist_name}-{version}.dist-info"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            f"{dist_info}/METADATA",
            f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n",
        )
        zf.writestr(f"{dist_info}/WHEEL", f"Wheel-Version: 1.0\nTag: {tag}\n")
        zf.writestr(f"{dist_info}/top_level.txt", f"{dist_name}\n")
        zf.writestr(f"{dist_name}/__init__.py", "VERSION = '1.2.0'\n")
        zf.writestr(f"{dist_info}/RECORD", "")
    raw = buf.getvalue()
    return fname, raw, hashlib.sha256(raw).hexdigest()


class _FakeHTTPResponse:
    def __init__(
        self,
        payload: bytes,
        *,
        content_length: int | None = None,
        chunk_limit: int | None = None,
        interrupt_after_first: bool = False,
    ) -> None:
        self._payload = payload
        self._pos = 0
        self._chunk_limit = chunk_limit
        self._interrupt = interrupt_after_first
        self.headers = (
            {"Content-Length": str(content_length)}
            if content_length is not None
            else {"Content-Length": str(len(payload))}
        )

    def read(self, n: int = -1) -> bytes:
        if self._pos >= len(self._payload):
            return b""
        take = n if (n is not None and n > 0) else len(self._payload)
        if self._chunk_limit is not None:
            take = min(take, self._chunk_limit)
        chunk = self._payload[self._pos : self._pos + take]
        self._pos += len(chunk)
        if self._interrupt:
            self._interrupt = False
            raise KeyboardInterrupt("Simulated Ctrl+C")
        return chunk

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, _t: Any, _v: Any, _tb: Any) -> None:
        return None


def _setup_synthetic_pyodide_env(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    pkg_name: str = "tinyfmt",
    pkg_version: str = "1.2.0",
) -> dict[str, Any]:
    wheel_name, wheel_bytes, wheel_sha = _make_synthetic_wheel_bytes(
        name=pkg_name, version=pkg_version
    )
    pyodide_lock_obj = {
        "info": {
            "abi_version": "2026_0",
            "arch": "wasm32",
            "platform": "emscripten_5_0_3",
            "python": "3.14.2",
        },
        "packages": {
            pkg_name: {
                "name": pkg_name,
                "version": pkg_version,
                "file_name": wheel_name,
                "sha256": wheel_sha,
                "depends": [],
                "imports": [pkg_name.replace("-", "_")],
                "install_dir": "site",
                "package_type": "package",
            }
        },
    }
    py_files = {
        "pyodide.mjs": b"export async function loadPyodide() {}\n",
        "pyodide.asm.mjs": b"// asm\n",
        "pyodide.asm.wasm": b"\x00asm\x01\x00\x00\x00",
        "python_stdlib.zip": b"PK\x05\x06" + b"\x00" * 18,
        "pyodide-lock.json": json.dumps(pyodide_lock_obj).encode("utf-8"),
        "package.json": b'{"name": "pyodide", "version": "314.0.8"}',
    }
    py_hashes = {k: hashlib.sha256(v).hexdigest() for k, v in py_files.items()}
    py_tgz, py_sha512 = _build_tgz_bytes(py_files)

    three_files = {k: f"// synthetic {k}\n".encode() for k in assets_mod.THREE_FILE_SHA256}
    three_hashes = {k: hashlib.sha256(v).hexdigest() for k, v in three_files.items()}
    three_tgz, three_sha512 = _build_tgz_bytes(three_files)

    monkeypatch.setattr(assets_mod, "PYODIDE_FILE_SHA256", py_hashes)
    monkeypatch.setattr(
        assets_mod,
        "_REQUIRED_PYODIDE_FILES",
        ("pyodide.mjs", "pyodide.asm.wasm", "python_stdlib.zip"),
    )
    monkeypatch.setattr(assets_mod, "PYODIDE_TARBALL_SHA512_B64", py_sha512)

    monkeypatch.setattr(assets_mod, "THREE_FILE_SHA256", three_hashes)
    monkeypatch.setattr(
        assets_mod, "_REQUIRED_THREE_FILES", tuple(assets_mod.THREE_FILE_SHA256)
    )
    monkeypatch.setattr(assets_mod, "THREE_TARBALL_SHA512_B64", three_sha512)

    cache_root = (tmp_path / "user_cache").resolve()
    monkeypatch.setenv("LOCALAPPDATA", str(cache_root))
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache_root))
    monkeypatch.delenv("PYFRONT_PYODIDE_DIR", raising=False)
    monkeypatch.delenv("PYFRONT_THREE_DIR", raising=False)

    return {
        "cache_root": cache_root,
        "py_files": py_files,
        "py_tgz": py_tgz,
        "three_files": three_files,
        "three_tgz": three_tgz,
        "wheel_name": wheel_name,
        "wheel_bytes": wheel_bytes,
        "wheel_sha": wheel_sha,
    }


# ---------------------------------------------------------------------------
# A. Locking
# ---------------------------------------------------------------------------


def test_lock_path_sanitization_and_separation(tmp_path: Path) -> None:
    p1 = resource_lock_path("pyodide-314.0.8", lock_dir=tmp_path)
    p2 = resource_lock_path("three-0.187.0", lock_dir=tmp_path)
    p3 = resource_lock_path("unsafe/resource:name?*", lock_dir=tmp_path)
    assert p1 != p2
    assert p1.parent == tmp_path.resolve()
    assert p3.parent == tmp_path.resolve()
    assert "/" not in p3.name and ":" not in p3.name


def test_lock_releases_after_exception(tmp_path: Path) -> None:
    lock_dir = tmp_path / "locks"
    with pytest.raises(ValueError, match="boom"), CacheLock("res-a", lock_dir=lock_dir):
        raise ValueError("boom")

    with CacheLock("res-a", timeout=0.5, lock_dir=lock_dir) as second:
        assert second.lock_path.exists()


def test_cross_process_lock_exclusion_timeout_and_resource_independence(tmp_path: Path) -> None:
    lock_dir = tmp_path / "locks"
    ready_file = tmp_path / "holder_ready.txt"
    release_file = tmp_path / "holder_release.txt"
    events_log = tmp_path / "events.log"
    src_root = str(Path(__file__).resolve().parents[2] / "packages" / "python")

    holder_code = f"""
import sys, time
from pathlib import Path
sys.path.insert(0, {src_root!r})
from pyfront.provisioning.locks import CacheLock

with CacheLock("pyodide-314.0.8", timeout=5.0, lock_dir=Path({str(lock_dir)!r})):
    with Path({str(events_log)!r}).open("a", encoding="utf-8") as fh:
        fh.write("holder_start\\n")
    Path({str(ready_file)!r}).write_text("locked", encoding="utf-8")
    deadline = time.monotonic() + 10.0
    while not Path({str(release_file)!r}).exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    with Path({str(events_log)!r}).open("a", encoding="utf-8") as fh:
        fh.write("holder_end\\n")
"""
    holder = subprocess.Popen([sys.executable, "-c", holder_code])
    try:
        deadline = time.monotonic() + 10.0
        while not ready_file.exists():
            assert holder.poll() is None, "Lock holder subprocess exited early"
            assert time.monotonic() < deadline
            time.sleep(0.02)

        # Different resource lock MUST acquire immediately without blocking
        t0 = time.monotonic()
        with CacheLock("three-0.187.0", timeout=0.5, lock_dir=lock_dir):
            pass
        assert (time.monotonic() - t0) < 0.45

        # Same resource lock from second process MUST time out while holder still holds lock
        wait_msgs: list[str] = []
        with (
            pytest.raises(LockAcquisitionTimeoutError, match="Timed out"),
            CacheLock(
                "pyodide-314.0.8",
                timeout=0.25,
                poll_interval=0.02,
                lock_dir=lock_dir,
                on_wait=wait_msgs.append,
            ),
        ):
            pass
        assert len(wait_msgs) == 1

        # Second competing subprocess blocks until holder releases
        waiter_code = f"""
import sys
from pathlib import Path
sys.path.insert(0, {src_root!r})
from pyfront.provisioning.locks import CacheLock

with CacheLock(
    "pyodide-314.0.8", timeout=10.0, poll_interval=0.02, lock_dir=Path({str(lock_dir)!r})
):
    with Path({str(events_log)!r}).open("a", encoding="utf-8") as fh:
        fh.write("waiter_start\\n")
        fh.write("waiter_end\\n")
"""
        waiter = subprocess.Popen([sys.executable, "-c", waiter_code])
        try:
            time.sleep(0.2)
            assert waiter.poll() is None, "Waiter bypassed active OS lock!"
            release_file.write_text("go", encoding="utf-8")
            assert waiter.wait(timeout=10) == 0
        finally:
            if waiter.poll() is None:
                waiter.kill()
        assert holder.wait(timeout=10) == 0
    finally:
        if holder.poll() is None:
            holder.kill()

    assert events_log.read_text(encoding="utf-8").splitlines() == [
        "holder_start",
        "holder_end",
        "waiter_start",
        "waiter_end",
    ]


# ---------------------------------------------------------------------------
# B. Atomic runtime downloads & cache verification
# ---------------------------------------------------------------------------


def test_atomic_runtime_downloads_and_fast_vs_sha256_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _setup_synthetic_pyodide_env(monkeypatch, tmp_path)

    def fake_urlopen(req: Any, timeout: float = 30.0) -> _FakeHTTPResponse:
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if url == assets_mod.PYODIDE_TARBALL_URL:
            return _FakeHTTPResponse(env["py_tgz"])
        if url == assets_mod.THREE_TARBALL_URL:
            return _FakeHTTPResponse(env["three_tgz"])
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    py_dir = tmp_path / "rt" / "pyodide"
    out_py = assets_mod.fetch_pyodide_runtime(dest=py_dir)
    assert out_py == py_dir.resolve()
    assert not [p for p in py_dir.parent.iterdir() if p.name.startswith(".pyfront-")]

    # Fast cache check succeeds on warm unmodified runtime
    fast = assets_mod.check_pyodide_cache(py_dir, full_verify=False)
    assert fast.valid is True
    assert fast.method == "fast_cache_check"

    # Tampering triggers discrepancy detection -> automatic SHA-256 verification catches it!
    target_file = py_dir / "pyodide.mjs"
    orig_bytes = target_file.read_bytes()
    target_file.write_bytes(b"TAMPERED!")
    tampered = assets_mod.check_pyodide_cache(py_dir, full_verify=False)
    assert tampered.valid is False
    assert tampered.method == "sha256"
    assert any("pyodide.mjs" in e for e in tampered.errors)

    # Restore valid file, then corrupt manifest -> falls back to full SHA-256 cleanly
    target_file.write_bytes(orig_bytes)
    (py_dir / assets_mod.PYODIDE_MANIFEST_FILENAME).write_text("{corrupt", encoding="utf-8")
    corrupt_manifest = assets_mod.check_pyodide_cache(py_dir, full_verify=False)
    assert corrupt_manifest.valid is True
    assert corrupt_manifest.method == "sha256"

    # Three.js acquisition + fast check
    three_dir = tmp_path / "rt" / "three"
    out_three = assets_mod.fetch_three_runtime(dest=three_dir)
    assert out_three == three_dir.resolve()
    t_fast = assets_mod.check_three_cache(three_dir, full_verify=False)
    assert t_fast.valid is True
    assert t_fast.method == "fast_cache_check"


def test_runtime_download_failures_retries_interrupt_and_windows_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _setup_synthetic_pyodide_env(monkeypatch, tmp_path)
    monkeypatch.setattr(assets_mod.time, "sleep", lambda _s: None)

    # 1. SHA-512 mismatch rejected before extraction
    monkeypatch.setattr(assets_mod, "PYODIDE_TARBALL_SHA512_B64", "badsha512==")
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda req, timeout=30: _FakeHTTPResponse(env["py_tgz"])
    )
    py_dest = tmp_path / "py_bad_sha512"
    with pytest.raises(RuntimeError, match="failed SHA-512 integrity check"):
        assets_mod.fetch_pyodide_runtime(dest=py_dest)
    assert not py_dest.exists()

    # Restore good SHA-512, break extracted file SHA-256
    env = _setup_synthetic_pyodide_env(monkeypatch, tmp_path)
    bad_files = dict(env["py_files"])
    bad_files["pyodide.mjs"] = b"corrupted!"
    bad_tgz, bad_sha512 = _build_tgz_bytes(bad_files)
    monkeypatch.setattr(assets_mod, "PYODIDE_TARBALL_SHA512_B64", bad_sha512)
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda req, timeout=30: _FakeHTTPResponse(bad_tgz)
    )
    py_bad_256 = tmp_path / "py_bad_256"
    with pytest.raises(RuntimeError, match="SHA-256 verification"):
        assets_mod.fetch_pyodide_runtime(dest=py_bad_256)
    assert not py_bad_256.exists()

    # 2. Partial download (Content-Length truncation) fails after bounded retries + corrupt archive
    env = _setup_synthetic_pyodide_env(monkeypatch, tmp_path)
    attempts = {"count": 0}

    def truncated_urlopen(_req: Any, timeout: float = 30.0) -> _FakeHTTPResponse:
        attempts["count"] += 1
        return _FakeHTTPResponse(env["py_tgz"][:20], content_length=len(env["py_tgz"]))

    monkeypatch.setattr(urllib.request, "urlopen", truncated_urlopen)
    with pytest.raises(RuntimeError, match="stage 'download'"):
        assets_mod.fetch_pyodide_runtime(dest=tmp_path / "py_trunc", max_attempts=3)
    assert attempts["count"] == 3

    # Permanent HTTP 404 is NOT retried
    err404_calls = {"count": 0}

    def http_404(_req: Any, timeout: float = 30.0) -> _FakeHTTPResponse:
        err404_calls["count"] += 1
        raise urllib.error.HTTPError("https://example.test/py.tgz", 404, "Not Found", {}, None)  # type: ignore[arg-type]

    monkeypatch.setattr(urllib.request, "urlopen", http_404)
    with pytest.raises(RuntimeError, match="permanent HTTP 404"):
        assets_mod.fetch_pyodide_runtime(dest=tmp_path / "py_404", max_attempts=3)
    assert err404_calls["count"] == 1

    # Corrupt tar archive fails cleanly at stage 'extract'
    corrupt_bytes = b"not-a-gzip-tarball"
    monkeypatch.setattr(
        assets_mod,
        "PYODIDE_TARBALL_SHA512_B64",
        base64.b64encode(hashlib.sha512(corrupt_bytes).digest()).decode("ascii"),
    )
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda _req, timeout=30: _FakeHTTPResponse(corrupt_bytes)
    )
    with pytest.raises(RuntimeError, match="stage 'extract'"):
        assets_mod.fetch_pyodide_runtime(dest=tmp_path / "py_corrupt_tgz")
    assert not (tmp_path / "py_corrupt_tgz").exists()

    # 3. Install valid cache first, then test KeyboardInterrupt + failed replace rollback + retry
    env = _setup_synthetic_pyodide_env(monkeypatch, tmp_path)
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda _req, timeout=30: _FakeHTTPResponse(env["py_tgz"])
    )
    valid_dest = (tmp_path / "rt_preserve" / "pyodide").resolve()
    assets_mod.fetch_pyodide_runtime(dest=valid_dest)
    assert assets_mod.verify_pyodide_runtime(valid_dest)[0]

    # KeyboardInterrupt during force re-download cleans up staging and preserves valid_dest
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda _req, timeout=30: _FakeHTTPResponse(
            env["py_tgz"], chunk_limit=10, interrupt_after_first=True
        ),
    )
    with pytest.raises(KeyboardInterrupt):
        assets_mod.fetch_pyodide_runtime(dest=valid_dest, force=True)
    assert assets_mod.verify_pyodide_runtime(valid_dest)[0]
    assert not [p for p in valid_dest.parent.iterdir() if p.name.startswith(".pyfront-staging-")]

    # Windows PermissionError transient retry succeeds (fail twice then succeed)
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda _req, timeout=30: _FakeHTTPResponse(env["py_tgz"])
    )
    real_replace = os.replace
    replace_state = {"calls": 0}

    def flaky_win_replace(src: Path, dst: Path) -> None:
        replace_state["calls"] += 1
        if replace_state["calls"] <= 2:
            raise PermissionError(13, "Simulated AV scanner lock")
        real_replace(src, dst)

    monkeypatch.setattr(assets_mod.os, "replace", flaky_win_replace)
    assets_mod.fetch_pyodide_runtime(dest=valid_dest, force=True)
    assert assets_mod.verify_pyodide_runtime(valid_dest)[0]
    assert replace_state["calls"] >= 3

    # Permanent failure on staging -> target swap rolls back backup_dir -> target_dir!
    def fail_staging_install(src: Path, dst: Path) -> None:
        src_p = Path(src)
        dst_p = Path(dst)
        if dst_p == valid_dest and src_p.name == "extracted":
            raise PermissionError(13, "Permanent lock during target swap")
        real_replace(src, dst)

    monkeypatch.setattr(assets_mod.os, "replace", fail_staging_install)
    with pytest.raises(RuntimeError, match="Previous valid cache was restored"):
        assets_mod.fetch_pyodide_runtime(dest=valid_dest, force=True)
    assert assets_mod.verify_pyodide_runtime(valid_dest)[0]


# ---------------------------------------------------------------------------
# C. Package cache
# ---------------------------------------------------------------------------


def test_atomic_wheel_cache_retries_mismatch_concurrency_and_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _setup_synthetic_pyodide_env(monkeypatch, tmp_path)
    monkeypatch.setattr(assets_mod.time, "sleep", lambda _s: None)

    assert "urlretrieve" not in Path(cache_mod.__file__ or "").read_text(encoding="utf-8")

    pyodide_dir = tmp_path / "pyodide"
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda _req, timeout=30: _FakeHTTPResponse(env["py_tgz"])
    )
    assets_mod.fetch_pyodide_runtime(dest=pyodide_dir)

    proj_dir = tmp_path / "app_proj"
    proj_dir.mkdir()
    (proj_dir / "pyfront.toml").write_text(
        '[client]\ndependencies = ["tinyfmt==1.2.0"]\n', encoding="utf-8"
    )
    cfg = load_pyfront_toml(proj_dir / "pyfront.toml")
    lock, _, _ = resolve_or_load_lockfile(
        cfg, proj_dir / "pyfront.lock.json", mode="auto", pyodide_dir=pyodide_dir
    )
    assert lock is not None

    # 1. Shared user cache default respects LOCALAPPDATA / XDG_CACHE_HOME
    shared_default = default_package_cache_dir(None, pyodide_version="314.0.8")
    assert env["cache_root"] in shared_default.parents
    local_default = default_package_cache_dir(proj_dir, pyodide_version="314.0.8")
    assert local_default == (proj_dir / ".pyfront" / "packages" / "314.0.8").resolve()

    # 2. SHA-256 mismatch leaves ZERO file at final wheel path
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda _req, timeout=30: _FakeHTTPResponse(b"bad-wheel-bytes")
    )
    with pytest.raises(RuntimeError, match="SHA-256 verification failed"):
        fetch_client_packages(lock, dest_dir=shared_default)
    assert not (shared_default / env["wheel_name"]).exists()
    assert not [p for p in shared_default.iterdir() if p.name.endswith(".part")]

    # 3. Retry after transient 503 then succeed atomically
    dl_calls = {"n": 0}

    def flaky_wheel_http(req: Any, timeout: float = 30.0) -> _FakeHTTPResponse:
        dl_calls["n"] += 1
        if dl_calls["n"] == 1:
            raise urllib.error.HTTPError("https://cdn.test/w.whl", 503, "Busy", {}, None)  # type: ignore[arg-type]
        return _FakeHTTPResponse(env["wheel_bytes"])

    monkeypatch.setattr(urllib.request, "urlopen", flaky_wheel_http)
    out = fetch_client_packages(lock, dest_dir=shared_default)
    assert out == shared_default
    assert dl_calls["n"] == 2
    assert (shared_default / env["wheel_name"]).read_bytes() == env["wheel_bytes"]

    # 4. Concurrent threads fetching the same wheel serialize cleanly via CacheLock
    concurrent_dir = tmp_path / "concurrent_pkgs"
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda _req, timeout=30: (time.sleep(0.05) or _FakeHTTPResponse(env["wheel_bytes"])),
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(fetch_client_packages, lock, dest_dir=concurrent_dir)
        f2 = pool.submit(fetch_client_packages, lock, dest_dir=concurrent_dir)
        assert f1.result() == concurrent_dir.resolve()
        assert f2.result() == concurrent_dir.resolve()
    assert (concurrent_dir / env["wheel_name"]).read_bytes() == env["wheel_bytes"]


# ---------------------------------------------------------------------------
# D. Lockfiles (atomicity, freshness, locked & frozen)
# ---------------------------------------------------------------------------


def test_lockfile_atomicity_freshness_locked_and_frozen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _setup_synthetic_pyodide_env(monkeypatch, tmp_path)
    pyodide_dir = tmp_path / "pyodide"
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda _req, timeout=30: _FakeHTTPResponse(env["py_tgz"])
    )
    assets_mod.fetch_pyodide_runtime(dest=pyodide_dir)

    proj = tmp_path / "proj"
    proj.mkdir()
    toml_path = proj / "pyfront.toml"
    toml_path.write_text(
        '[runtime]\npython = "3.14"\n[client]\ndependencies = ["tinyfmt==1.2.0"]\n',
        encoding="utf-8",
    )
    cfg = load_pyfront_toml(toml_path)
    lock_path = proj / "pyfront.lock.json"

    # Missing lockfile in locked/frozen fails loudly
    with pytest.raises(LockfileError, match="locked mode"):
        resolve_or_load_lockfile(cfg, lock_path, mode="locked")
    with pytest.raises(LockfileError, match="frozen mode"):
        resolve_or_load_lockfile(cfg, lock_path, mode="frozen")

    # Atomic lockfile write preserves schema version 1
    lock, freshness, wrote = resolve_or_load_lockfile(
        cfg, lock_path, mode="auto", pyodide_dir=pyodide_dir
    )
    assert wrote is True
    assert lock is not None
    assert freshness is not None and freshness.is_fresh is True
    raw_lock = json.loads(lock_path.read_text(encoding="utf-8"))
    assert raw_lock["pyfront_lock_version"] == 1
    orig_lock_text = lock_path.read_text(encoding="utf-8")

    # Failed write_lockfile preserves previous lockfile intact!
    def fail_replace(_src: Path, _dst: Path) -> None:
        raise OSError("Simulated disk failure during lock replace")

    monkeypatch.setattr(resolver_mod, "_replace_file_with_retry", fail_replace)
    with pytest.raises(OSError, match="Simulated disk failure"):
        write_lockfile(lock, lock_path)
    assert lock_path.read_text(encoding="utf-8") == orig_lock_text
    assert not [p for p in proj.iterdir() if p.name.endswith(".tmp")]

    # Fresh lockfile passes in locked mode without mutation
    loaded, fr2, wrote2 = resolve_or_load_lockfile(cfg, lock_path, mode="locked")
    assert loaded is not None and fr2 is not None and fr2.is_fresh and wrote2 is False

    # Direct dep drift, constraint drift, preload drift, runtime drift
    added_toml = proj / "added.toml"
    added_toml.write_text(
        '[client]\ndependencies = ["tinyfmt==1.2.0", "extra-dep"]\n', encoding="utf-8"
    )
    fr_add = check_lockfile_freshness(load_pyfront_toml(added_toml), lock)
    assert not fr_add.is_fresh
    assert fr_add.missing_direct_dependencies == ("extra-dep",)

    constr_toml = proj / "constr.toml"
    constr_toml.write_text('[client]\ndependencies = ["tinyfmt>=2.0"]\n', encoding="utf-8")
    fr_con = check_lockfile_freshness(load_pyfront_toml(constr_toml), lock)
    assert not fr_con.is_fresh
    assert fr_con.constraint_mismatches

    preload_toml = proj / "preload.toml"
    preload_toml.write_text(
        '[client]\ndependencies = ["tinyfmt==1.2.0"]\npreload = []\n', encoding="utf-8"
    )
    # Empty preload falls back to dependencies in config,
    # so test explicit different preload item instead:
    preload_toml.write_text(
        '[client]\ndependencies = ["tinyfmt==1.2.0"]\npreload = ["tinyfmt", "other"]\n',
        encoding="utf-8",
    )
    fr_pre = check_lockfile_freshness(load_pyfront_toml(preload_toml), lock)
    assert not fr_pre.is_fresh
    assert fr_pre.preload_mismatch is True

    rt_toml = proj / "rt.toml"
    rt_toml.write_text(
        '[runtime]\npython = "3.13"\n[client]\ndependencies = ["tinyfmt==1.2.0"]\n',
        encoding="utf-8",
    )
    fr_rt = check_lockfile_freshness(load_pyfront_toml(rt_toml), lock)
    assert not fr_rt.is_fresh
    assert fr_rt.runtime_mismatch is True

    # Locked mode & auto mode reject stale lockfile WITHOUT mutating it!
    drifted_cfg = load_pyfront_toml(added_toml)
    with pytest.raises(LockfileDriftError):
        resolve_or_load_lockfile(drifted_cfg, lock_path, mode="locked")
    with pytest.raises(LockfileDriftError):
        resolve_or_load_lockfile(drifted_cfg, lock_path, mode="auto")
    assert lock_path.read_text(encoding="utf-8") == orig_lock_text

    # Frozen mode consumes structurally valid lockfile as-is without rewriting it!
    frozen_lock, frozen_fr, frozen_wrote = resolve_or_load_lockfile(
        drifted_cfg, lock_path, mode="frozen"
    )
    assert frozen_lock is not None and frozen_fr is None and frozen_wrote is False
    assert lock_path.read_text(encoding="utf-8") == orig_lock_text

    # Frozen mode rejects structurally corrupt lockfile
    bad_lock_path = proj / "corrupt.lock.json"
    bad_lock_path.write_text('{"pyfront_lock_version": 99}', encoding="utf-8")
    with pytest.raises(LockfileError):
        resolve_or_load_lockfile(drifted_cfg, bad_lock_path, mode="frozen")


# ---------------------------------------------------------------------------
# E. AST feature detection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("import pyfront.graphics3d\n", True),
        ("import pyfront.graphics3d as g3d\n", True),
        ("from pyfront.graphics3d import Scene\n", True),
        ("from pyfront import View3D\n", True),
        ("import pyfront as pf\ndef page(): return pf.View3D()\n", True),
        ("import pyfront as pf\nmod = pf.graphics3d\n", True),
        (
            '"""Docstring mentions pyfront.graphics3d and pf.View3D."""\n'
            "# import pyfront.graphics3d\n"
            "import pyfront as pf\n"
            "TEXT = 'from pyfront import View3D'\n"
            "def page(): return pf.Text(TEXT)\n",
            False,
        ),
        (
            "from typing import TYPE_CHECKING\n"
            "import typing as t\n"
            "if TYPE_CHECKING:\n"
            "    from pyfront import View3D\n"
            "if t.TYPE_CHECKING:\n"
            "    import pyfront.graphics3d\n"
            "import pyfront as pf\n"
            "def page(): return pf.Text('2d')\n",
            False,
        ),
        (
            "if False:\n"
            "    import pyfront.graphics3d\n"
            "if 0:\n"
            "    from pyfront import View3D\n"
            "if None:\n"
            "    import pyfront as pf\n"
            "    x = pf.graphics3d\n",
            False,
        ),
        (
            "if False:\n"
            "    x = 1\n"
            "else:\n"
            "    from pyfront import View3D\n",
            True,
        ),
    ],
)
def test_ast_three_detection_cases(code: str, expected: bool) -> None:
    res = detect_features_from_sources({"client.py": code})
    assert res.needs_three is expected


def test_ast_detection_multimodule_singlefile_server_isolation_and_boundary(
    tmp_path: Path,
) -> None:
    # Multi-module client bundle picks up 3D from child module, ignores unreferenced server file
    (tmp_path / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "server_only.py").write_text("import pyfront.graphics3d\n", encoding="utf-8")
    (tmp_path / "scene_mod.py").write_text(
        "import pyfront as pf\ndef make_cube(): return pf.View3D()\n", encoding="utf-8"
    )
    entry = tmp_path / "main_client.py"
    entry.write_text("from .scene_mod import make_cube\n", encoding="utf-8")

    feat_multi = detect_app_features(client_file=entry)
    assert feat_multi.needs_three is True
    assert "scene_mod.py" in feat_multi.scanned_modules
    assert "server_only.py" not in feat_multi.scanned_modules

    # Single-file app ignores @app.server mentioning View3D or graphics3d comments
    single_mod = tmp_path / "single_app.py"
    single_mod.write_text(
        """
import pyfront as pf

app = pf.App()

@app.server
def backend_helper():
    # Mention View3D inside server function body cleanly outside client extraction
    label = "pf.View3D"
    return label

@app.page("/")
def home():
    return pf.Text("2D only")
""",
        encoding="utf-8",
    )
    sys.path.insert(0, str(tmp_path))
    try:
        import importlib

        mod = importlib.import_module("single_app")
        feat_single = detect_app_features(app_obj=mod.app)
        assert feat_single.needs_three is False
    finally:
        sys.path.remove(str(tmp_path))
        sys.modules.pop("single_app", None)

    # Boundary violations propagate cleanly instead of being bypassed
    bad_client = tmp_path / "bad_client.py"
    bad_client.write_text("import sqlite3\nimport pyfront.graphics3d\n", encoding="utf-8")
    with pytest.raises(ExecutionBoundaryError, match="sqlite3"):
        detect_app_features(client_file=bad_client)


# ---------------------------------------------------------------------------
# F. Host dependencies
# ---------------------------------------------------------------------------


def test_host_dependency_diagnostics_no_subprocess(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbid_exec(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("Host diagnostics must NEVER invoke subprocesses or installers!")

    monkeypatch.setattr(subprocess, "run", forbid_exec)
    monkeypatch.setattr(subprocess, "Popen", forbid_exec)

    results = check_host_dependencies(
        [
            "starlette>=0.1",
            "definitely-missing-pyfront-pkg>=1.0",
            "starlette>=999.0",
            "uvicorn[standard]>=0.1; sys_platform != 'nonexistent'",
            "invalid @@@ spec",
        ]
    )
    by_req = {r.requirement: r for r in results}

    assert by_req["starlette>=0.1"].status == "ok"
    assert by_req["starlette>=0.1"].installed_version is not None

    missing = by_req["definitely-missing-pyfront-pkg>=1.0"]
    assert missing.status == "missing"
    assert missing.remediation and "uv sync" in missing.remediation

    incompat = by_req["starlette>=999.0"]
    assert incompat.status == "incompatible"
    assert incompat.installed_version is not None
    assert incompat.remediation and "uv sync" in incompat.remediation

    assert by_req["uvicorn[standard]>=0.1; sys_platform != 'nonexistent'"].status == "unknown"
    assert by_req["invalid @@@ spec"].status == "unknown"


# ---------------------------------------------------------------------------
# G. Provisioning engine, config, UI & architecture boundary
# ---------------------------------------------------------------------------


def test_runtime_three_config_validation() -> None:
    from pyfront.deps.config import parse_pyfront_toml_data

    cfg_default = parse_pyfront_toml_data({})
    assert cfg_default.runtime.three == "auto"
    assert parse_pyfront_toml_data({"runtime": {"three": True}}).runtime.three is True
    assert parse_pyfront_toml_data({"runtime": {"three": False}}).runtime.three is False
    assert parse_pyfront_toml_data({"runtime": {"three": "auto"}}).runtime.three == "auto"

    for invalid in ("true", "false", "enabled", 1, 0):
        with pytest.raises(DependencyConfigError, match="Unsupported \\[runtime\\]\\.three"):
            parse_pyfront_toml_data({"runtime": {"three": invalid}})


def test_provisioning_engine_full_matrix_and_no_asgi_coupling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _setup_synthetic_pyodide_env(monkeypatch, tmp_path)
    monkeypatch.setattr(assets_mod.time, "sleep", lambda _s: None)

    requests_seen: list[str] = []

    def tracking_urlopen(req: Any, timeout: float = 30.0) -> _FakeHTTPResponse:
        url = req.full_url if hasattr(req, "full_url") else str(req)
        requests_seen.append(url)
        if url == assets_mod.PYODIDE_TARBALL_URL:
            return _FakeHTTPResponse(env["py_tgz"])
        if url == assets_mod.THREE_TARBALL_URL:
            return _FakeHTTPResponse(env["three_tgz"])
        if url.endswith(env["wheel_name"]):
            return _FakeHTTPResponse(env["wheel_bytes"])
        raise AssertionError(f"Unexpected network URL: {url}")

    monkeypatch.setattr(urllib.request, "urlopen", tracking_urlopen)

    # Project 1: 2D app with browser dep, shared cache default
    proj1 = tmp_path / "proj1"
    (proj1 / "client").mkdir(parents=True)
    (proj1 / "client" / "main.py").write_text(
        "import tinyfmt\nimport pyfront as pf\ndef home(): return pf.Text('hi')\n",
        encoding="utf-8",
    )
    (proj1 / "pyfront.toml").write_text(
        '[app]\nname = "p1"\nclient_entry = "client/main.py"\n'
        '[runtime]\nthree = "auto"\n'
        '[client]\ndependencies = ["tinyfmt==1.2.0"]\n',
        encoding="utf-8",
    )

    # Plan makes ZERO network calls and writes ZERO files
    plan1 = plan_provisioning(proj1)
    assert plan1.planned_only is True
    assert requests_seen == []
    assert not (proj1 / "pyfront.lock.json").exists()
    assert plan1.features.needs_three is False

    # Fresh provision downloads Pyodide + wheel, skips Three.js, writes lockfile
    rep1 = provision_project(proj1)
    assert rep1.ok is True
    assert (proj1 / "pyfront.lock.json").is_file()
    res1 = {r.name: r for r in rep1.resources}
    assert res1["pyodide"].state == ResourceState.DOWNLOADED
    assert res1["three"].state == ResourceState.SKIPPED
    assert res1["client_packages"].state == ResourceState.DOWNLOADED
    assert len(requests_seen) == 2

    # Warm cache reuses Pyodide (fast_cache_check) & packages with ZERO HTTP calls
    requests_seen.clear()
    rep1_warm = provision_project(proj1)
    assert rep1_warm.ok is True
    assert requests_seen == []
    res1_warm = {r.name: r for r in rep1_warm.resources}
    assert res1_warm["pyodide"].state == ResourceState.REUSED
    assert res1_warm["pyodide"].verification_method == "fast_cache_check"
    assert res1_warm["client_packages"].state == ResourceState.REUSED

    # Offline mode succeeds on warm cache with ZERO network calls
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("Network forbidden offline!")),
    )
    rep1_offline = provision_project(proj1, options=ProvisionOptions(offline=True))
    assert rep1_offline.ok is True
    # Offline mode fails loudly when cache missing
    empty_proj = tmp_path / "empty_offline"
    empty_proj.mkdir()
    rep_offline_miss = provision_project(
        empty_proj,
        options=ProvisionOptions(offline=True, pyodide_dir=tmp_path / "nonexistent_py"),
    )
    assert rep_offline_miss.ok is False
    assert rep_offline_miss.errors

    # Project 2 reuses Project 1's shared Pyodide & package cache + triggers Three.js via AST
    monkeypatch.setattr(urllib.request, "urlopen", tracking_urlopen)
    requests_seen.clear()
    proj2 = tmp_path / "proj2"
    (proj2 / "client").mkdir(parents=True)
    (proj2 / "client" / "main.py").write_text(
        "from pyfront import View3D\n", encoding="utf-8"
    )
    (proj2 / "pyfront.toml").write_text(
        '[app]\nname = "p2"\nclient_entry = "client/main.py"\n'
        '[client]\ndependencies = ["tinyfmt==1.2.0"]\n',
        encoding="utf-8",
    )
    rep2 = provision_project(proj2)
    assert rep2.ok is True
    assert rep2.features.needs_three is True
    res2 = {r.name: r for r in rep2.resources}
    assert res2["pyodide"].state == ResourceState.REUSED
    assert res2["client_packages"].state == ResourceState.REUSED
    assert res2["three"].state == ResourceState.DOWNLOADED
    assert requests_seen == [assets_mod.THREE_TARBALL_URL]

    # Explicit three=True and three=False overrides
    proj3 = tmp_path / "proj3"
    (proj3 / "client").mkdir(parents=True)
    (proj3 / "client" / "main.py").write_text("import pyfront as pf\n", encoding="utf-8")
    (proj3 / "pyfront.toml").write_text(
        '[app]\nname = "p3"\nclient_entry = "client/main.py"\n[runtime]\nthree = true\n',
        encoding="utf-8",
    )
    requests_seen.clear()
    rep3_true = provision_project(proj3)
    assert rep3_true.ok is True
    assert {r.name: r for r in rep3_true.resources}["three"].state == ResourceState.REUSED

    (proj3 / "client" / "main.py").write_text("from pyfront import View3D\n", encoding="utf-8")
    (proj3 / "pyfront.toml").write_text(
        '[app]\nname = "p3"\nclient_entry = "client/main.py"\n[runtime]\nthree = false\n',
        encoding="utf-8",
    )
    rep3_false = provision_project(proj3)
    assert {r.name: r for r in rep3_false.resources}["three"].state == ResourceState.SKIPPED

    # Corrupt cache auto-recovery + force replacement
    py_cached_dir = Path(res1["pyodide"].path or "")
    (py_cached_dir / "pyodide.mjs").write_bytes(b"corrupted!")
    requests_seen.clear()
    rep_recover = provision_project(proj1)
    assert rep_recover.ok is True
    assert {r.name: r for r in rep_recover.resources}["pyodide"].state == ResourceState.DOWNLOADED
    assert assets_mod.PYODIDE_TARBALL_URL in requests_seen

    requests_seen.clear()
    rep_force = provision_project(proj1, options=ProvisionOptions(force=True))
    assert rep_force.ok is True
    assert len(requests_seen) == 2

    # Stale lockfile in auto & locked vs frozen modes
    (proj1 / "pyfront.toml").write_text(
        '[app]\nname = "p1"\nclient_entry = "client/main.py"\n'
        '[client]\ndependencies = ["tinyfmt==1.2.0", "extra-missing"]\n',
        encoding="utf-8",
    )
    orig_lock = (proj1 / "pyfront.lock.json").read_text(encoding="utf-8")
    rep_auto_drift = provision_project(proj1, options=ProvisionOptions(mode=ProvisionMode.AUTO))
    assert rep_auto_drift.ok is False
    assert (proj1 / "pyfront.lock.json").read_text(encoding="utf-8") == orig_lock

    rep_frozen = provision_project(proj1, options=ProvisionOptions(mode=ProvisionMode.FROZEN))
    assert rep_frozen.ok is True
    assert (proj1 / "pyfront.lock.json").read_text(encoding="utf-8") == orig_lock

    # JSON & ASCII UI formatting
    parsed = json.loads(rep1_warm.to_json())
    assert parsed["ok"] is True
    text_out = format_provision_report(rep1_warm)
    assert "[cache]" in text_out and text_out.isascii()
    quiet_out = format_provision_report(rep1_warm, quiet=True)
    assert quiet_out.startswith("[ready]")

    # Architecture boundary: ASGI builder must NOT invoke provisioning
    called = {"count": 0}
    monkeypatch.setattr(
        "pyfront.provisioning.engine.provision_project",
        lambda *_a, **_kw: called.__setitem__("count", called["count"] + 1),
    )
    single_app = pf.App(title="No Auto Provision", pyodide_dir=py_cached_dir)

    @single_app.page("/")
    def _index() -> pf.VNode:
        return pf.Text("ok")

    _ = single_app.asgi_app
    assert called["count"] == 0
    assert "pyfront.browser_runtime.server" in sys.modules
    server_src = (
        Path(__file__).resolve().parents[2]
        / "packages"
        / "python"
        / "pyfront"
        / "browser_runtime"
        / "server.py"
    ).read_text(encoding="utf-8")
    assert "pyfront.provisioning" not in server_src
