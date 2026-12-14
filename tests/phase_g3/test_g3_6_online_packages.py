"""G3.6 live online package validation against official Pyodide 314.0.8 CDN.

Run with `PYFRONT_RUN_ONLINE_PACKAGE_TEST=1`. Skipped in offline runs unless opted in.
"""

from __future__ import annotations

import json
import os
import socket
import threading
import time
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn

import pyfront as pf
from pyfront.browser_runtime.assets import PYODIDE_VERSION, resolve_pyodide_dir
from pyfront.deps.cache import fetch_client_packages, verify_client_packages
from pyfront.deps.config import load_pyfront_toml
from pyfront.deps.resolver import (
    IncompatiblePackageError,
    LockedPackage,
    PyFrontLock,
    inspect_local_wheel,
    normalize_package_name,
    resolve_client_dependencies,
    write_lockfile,
)

OFFICIAL_PYODIDE_CDN = f"https://cdn.jsdelivr.net/pyodide/v{PYODIDE_VERSION}/full/"


@contextmanager
def _running_asgi(asgi_app: Any) -> Iterator[str]:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])
    srv = uvicorn.Server(uvicorn.Config(asgi_app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{base}/_pyfront/health", timeout=0.5).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    else:
        srv.should_exit = True
        thread.join(timeout=5)
        raise RuntimeError("G3.6 Uvicorn server failed to start.")
    try:
        yield base
    finally:
        srv.should_exit = True
        thread.join(timeout=5)


@pytest.mark.online
@pytest.mark.skipif(
    os.environ.get("PYFRONT_RUN_ONLINE_PACKAGE_TEST") != "1",
    reason="Online CDN test requires explicit PYFRONT_RUN_ONLINE_PACKAGE_TEST=1 opt-in.",
)
def test_g3_6_live_online_package_fetch_verify_browser_and_offline_reload(tmp_path: Path) -> None:
    pyodide_dir = resolve_pyodide_dir()
    if pyodide_dir is None:
        pytest.skip("Self-hosted Pyodide runtime assets missing.")
    pw = pytest.importorskip("playwright.sync_api")

    # 1. Configure temporary isolated project + cache under tmp_path/.pyfront/packages/314.0.8/
    proj = tmp_path / "online_pkg_app"
    (proj / "client").mkdir(parents=True)
    toml_path = proj / "pyfront.toml"
    toml_path.write_text(
        f'''[app]
name = "online-pkg-app"
client_entry = "client/main.py"

[runtime]
engine = "pyodide"
python = "3.14"
version = "{PYODIDE_VERSION}"
snapshot_cache = true

[client]
dependencies = ["packaging", "pydantic", "numpy"]
''',
        encoding="utf-8",
    )
    cfg = load_pyfront_toml(toml_path)
    lock = resolve_client_dependencies(cfg, pyodide_dir=pyodide_dir)
    lock_path = write_lockfile(lock, proj / "pyfront.lock.json")
    assert lock_path.is_file()

    # 2. Fetch real wheels from https://cdn.jsdelivr.net/pyodide/v314.0.8/full/ with SHA-256 check
    cache_dir = proj / ".pyfront" / "packages" / PYODIDE_VERSION
    logs: list[str] = []
    out_cache = fetch_client_packages(
        lock,
        dest_dir=cache_dir,
        pyodide_package_base_url=OFFICIAL_PYODIDE_CDN,
        allow_network=True,
        progress_cb=logs.append,
    )
    assert out_cache == cache_dir.resolve()
    diag = verify_client_packages(lock, cache_dir)
    assert diag.ready is True
    assert diag.cached_ok == len(lock.packages)

    # Record verified package inventory, sizes, dependencies, and inspect wheel METADATA
    records: list[dict[str, Any]] = []
    locked_names = set(lock.packages.keys())
    for key, pkg in sorted(lock.packages.items()):
        whl_path = cache_dir / pkg.file_name
        size_bytes = whl_path.stat().st_size
        # Validate wheel tag & zip integrity using inspect_local_wheel
        w_info = inspect_local_wheel(whl_path)
        assert w_info.sha256 == pkg.sha256
        records.append(
            {
                "key": key,
                "name": pkg.name,
                "version": pkg.version,
                "file_name": pkg.file_name,
                "size_bytes": size_bytes,
                "sha256": pkg.sha256,
                "depends": list(pkg.depends),
                "pure_python": pkg.pure_python,
            }
        )
        # Ensure wheel doesn't smuggle undeclared browser dependencies outside Pyodide lockfile
        with zipfile.ZipFile(whl_path) as zf:
            assert any(n.endswith(".dist-info/METADATA") for n in zf.namelist())
        for d in pkg.depends:
            assert normalize_package_name(d) in locked_names

    total_bytes = sum(r["size_bytes"] for r in records)
    print("\nG3_6_DOWNLOADED_PACKAGES=" + json.dumps(records, indent=2))
    print(f"G3_6_TOTAL_BYTES={total_bytes} ({total_bytes / (1024 * 1024):.2f} MiB)")

    # 3. Repeated cached run with network DISABLED (`allow_network=False`) must reuse cache offline
    repeat_logs: list[str] = []
    fetch_client_packages(
        lock,
        dest_dir=cache_dir,
        allow_network=False,
        progress_cb=repeat_logs.append,
    )
    assert len(repeat_logs) == len(lock.packages)
    assert all("Cached " in line and " OK" in line for line in repeat_logs)

    # 4. Rejections: hash mismatch, native incompatible wheel, and unexpected/server package
    bad_pkg = lock.packages["packaging"]
    bad_lock = PyFrontLock(
        lock_version=lock.lock_version,
        engine=lock.engine,
        pyodide_version=lock.pyodide_version,
        python_version=lock.python_version,
        abi_version=lock.abi_version,
        platform=lock.platform,
        direct_dependencies=("packaging",),
        preload=("packaging",),
        packages={
            "packaging": LockedPackage(
                name=bad_pkg.name,
                version=bad_pkg.version,
                file_name=bad_pkg.file_name,
                sha256="0" * 64,
                depends=(),
                imports=("packaging",),
                source="pyodide",
            )
        },
    )
    with pytest.raises(RuntimeError, match="SHA-256 verification failed"):
        fetch_client_packages(
            bad_lock,
            dest_dir=tmp_path / "bad_hash_cache",
            pyodide_package_base_url=OFFICIAL_PYODIDE_CDN,
            allow_network=True,
        )

    native_whl = tmp_path / "fake_native-1.0.0-cp314-cp314-win_amd64.whl"
    with zipfile.ZipFile(native_whl, "w") as zf:
        zf.writestr("fake_native/__init__.py", "")
    with pytest.raises(IncompatiblePackageError, match="cannot run in Pyodide WebAssembly"):
        inspect_local_wheel(native_whl)

    bad_toml = tmp_path / "bad_deps.toml"
    bad_toml.write_text('[app]\nname="x"\n\n[client]\ndependencies=["totally-unknown-pkg"]\n')
    with pytest.raises(IncompatiblePackageError, match="was not found"):
        resolve_client_dependencies(load_pyfront_toml(bad_toml), pyodide_dir=pyodide_dir)

    # 5. Browser E2E: serve verified local wheels & verify real Pyodide import + execution + offline
    client_py = proj / "client" / "main.py"
    client_py.write_text(
        '''import numpy as np
from packaging.version import Version
from pydantic import BaseModel
import pyfront as pf


class UserCard(BaseModel):
    name: str
    score: int


def home():
    v_ok = Version("2.0.1") > Version("1.9.0")
    u = UserCard(name="Alice", score="42")
    norm_val = pf.state(float(np.linalg.norm(np.array([3.0, 4.0]))))
    unexp_err = pf.state("untested")
    diag = pf.runtime_diagnostics()

    async def test_unexpected():
        try:
            await pf.load_package("unexpected-pkg-g36")
            unexp_err.set("UNEXPECTED_SUCCEEDED")
        except Exception as exc:
            unexp_err.set(f"REJECTED:{type(exc).__name__}")

    def scale_vector():
        norm_val.set(float(np.linalg.norm(np.array([6.0, 8.0]))))

    return pf.Page(
        pf.Column(
            pf.Heading("G3.6 Online Packages"),
            pf.Text(
                lambda: f"v_ok={v_ok};user={u.name}:{u.score};norm={norm_val.value:.1f}",
                test_id="pkg-res",
            ),
            pf.Text(f"snap={diag['snapshot_hit']}", test_id="snap-flag"),
            pf.Text(lambda: unexp_err.value, test_id="unexp-res"),
            pf.Button("Scale", test_id="btn-scale", on_click=scale_vector),
            pf.Button("Test Unexpected", test_id="btn-unexp", on_click=test_unexpected),
        )
    )
''',
        encoding="utf-8",
    )

    app = pf.App(
        title="G3.6 Online Ecosystem Test",
        client_file=client_py,
        pyfront_toml=toml_path,
        pyodide_dir=pyodide_dir,
    )

    with _running_asgi(app.asgi_app) as base_url:
        h_resp = httpx.get(f"{base_url}/_pyfront/health").json()
        assert h_resp["dependencies"]["ready"] is True
        assert h_resp["dependencies"]["cached_ok"] == len(lock.packages)

        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            ctx = browser.new_context()

            external_requests: list[str] = []

            def _track_routes(route: Any) -> None:
                req_url = str(route.request.url)
                if not req_url.startswith(base_url):
                    external_requests.append(req_url)
                    route.abort()
                else:
                    route.continue_()

            ctx.route("**/*", _track_routes)

            page1 = ctx.new_page()
            console_errors: list[str] = []
            page1.on(
                "console",
                lambda m: console_errors.append(m.text) if m.type == "error" else None,
            )
            page1.goto(base_url, wait_until="domcontentloaded")
            page1.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
                timeout=60000,
            )
            got1 = page1.get_by_test_id("pkg-res").inner_text()
            assert got1 == "v_ok=True;user=Alice:42;norm=5.0"
            assert page1.get_by_test_id("snap-flag").inner_text() == "snap=False"
            assert console_errors == []

            page1.get_by_test_id("btn-scale").click()
            page1.wait_for_timeout(150)
            got1_scaled = page1.get_by_test_id("pkg-res").inner_text()
            assert got1_scaled == "v_ok=True;user=Alice:42;norm=10.0"

            # Verify unexpected runtime loadPackage fails explicitly
            page1.get_by_test_id("btn-unexp").click()
            page1.wait_for_function(
                "() => (document.querySelector('[data-testid=\"unexp-res\"]')"
                "?.textContent || '').startsWith('REJECTED:')",
                timeout=10000,
            )

            # Allow IDB snapshot write before reload
            page1.wait_for_timeout(500)
            page1.close()

            # Offline warm reload: zero external requests, snapshot restores cached state cleanly
            page2 = ctx.new_page()
            page2.goto(base_url, wait_until="domcontentloaded")
            page2.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
                timeout=45000,
            )
            got2 = page2.get_by_test_id("pkg-res").inner_text()
            assert got2 == "v_ok=True;user=Alice:42;norm=5.0"
            assert page2.get_by_test_id("snap-flag").inner_text() == "snap=True"
            page2.get_by_test_id("btn-scale").click()
            page2.wait_for_timeout(150)
            got2_scaled = page2.get_by_test_id("pkg-res").inner_text()
            assert got2_scaled == "v_ok=True;user=Alice:42;norm=10.0"
            assert external_requests == []
            browser.close()
