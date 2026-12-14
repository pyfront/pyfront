"""Browser-side Python dependency loading and runtime diagnostics inside Pyodide."""

from __future__ import annotations

import importlib
import sys
from collections.abc import Sequence
from typing import Any

_LOADED_PACKAGES: list[str] = []
_RUNTIME_META: dict[str, Any] = {
    "pyodide_version": "314.0.8",
    "snapshot_hit": False,
    "preloaded_packages": [],
    "timings": {},
}


def _configure_runtime_meta(
    *,
    pyodide_version: str = "314.0.8",
    snapshot_hit: bool = False,
    preloaded_packages: Sequence[str] = (),
    timings: dict[str, Any] | None = None,
) -> None:
    _RUNTIME_META["pyodide_version"] = pyodide_version
    _RUNTIME_META["snapshot_hit"] = bool(snapshot_hit)
    _RUNTIME_META["preloaded_packages"] = list(preloaded_packages)
    if timings is not None:
        _RUNTIME_META["timings"] = dict(timings)
    for name in preloaded_packages:
        if name not in _LOADED_PACKAGES:
            _LOADED_PACKAGES.append(name)


async def load_package(names: str | Sequence[str]) -> list[str]:
    """Lazily load declared Pyodide/browser Python package(s) into the Worker runtime."""
    pkg_list = [names] if isinstance(names, str) else [str(n) for n in names if str(n).strip()]
    if not pkg_list:
        return list(_LOADED_PACKAGES)

    try:
        pyodide_js = importlib.import_module("pyodide_js")
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "pf.load_package() is only available inside the browser Pyodide runtime."
        ) from exc

    missing_or_pending = [p for p in pkg_list if p not in _LOADED_PACKAGES]
    if missing_or_pending:
        try:
            await pyodide_js.loadPackage(missing_or_pending)
            loaded_map = getattr(pyodide_js, "loadedPackages", None)
            if loaded_map is not None:
                raw_keys = (
                    loaded_map.object_keys()
                    if hasattr(loaded_map, "object_keys")
                    else loaded_map
                )
                loaded_keys = {str(k) for k in raw_keys}
                for pkg in missing_or_pending:
                    if pkg not in loaded_keys and pkg.replace("_", "-") not in loaded_keys:
                        raise RuntimeError(f"Package {pkg!r} was not loaded into Pyodide.")
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                f"Failed to load browser package(s) {missing_or_pending!r}. "
                "Verify pyfront.toml/pyfront.lock.json and run `pyfront deps fetch`."
            ) from exc
        for p in missing_or_pending:
            if p not in _LOADED_PACKAGES:
                _LOADED_PACKAGES.append(p)
        importlib.invalidate_caches()
    return list(_LOADED_PACKAGES)


def runtime_diagnostics() -> dict[str, Any]:
    """Return structured PyFront browser runtime & package diagnostics."""
    return {
        "implementation": sys.implementation.name,
        "python_version": sys.version.split()[0],
        "platform": sys.platform,
        "pyodide_version": _RUNTIME_META["pyodide_version"],
        "snapshot_hit": _RUNTIME_META["snapshot_hit"],
        "preloaded_packages": list(_RUNTIME_META["preloaded_packages"]),
        "loaded_packages": list(_LOADED_PACKAGES),
        "timings": dict(_RUNTIME_META["timings"]),
    }
