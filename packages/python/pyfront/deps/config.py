"""Schema parsing and browser/server isolation checks for `pyfront.toml`."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pyfront.browser_runtime.assets import PYODIDE_VERSION

SUPPORTED_PYTHON_MINORS = frozenset({"3.14", "3.13", "3.12", "3.11"})

SERVER_ONLY_PACKAGES = frozenset(
    {
        "anyio",
        "asyncpg",
        "boto3",
        "botocore",
        "celery",
        "django",
        "fastapi",
        "flask",
        "psycopg",
        "psycopg2",
        "psycopg2-binary",
        "pymysql",
        "python-dotenv",
        "redis",
        "sqlalchemy",
        "starlette",
        "uvicorn",
    }
)


class DependencyConfigError(ValueError):
    """Raised when `pyfront.toml` has an invalid schema or violates client/server isolation."""


@dataclass(frozen=True, slots=True)
class AppSection:
    name: str = "pyfront-app"
    title: str | None = None
    client_entry: str | None = None


ThreeMode = Literal["auto"] | bool


@dataclass(frozen=True, slots=True)
class RuntimeSection:
    python: str = "3.14"
    engine: str = "pyodide"
    version: str = PYODIDE_VERSION
    snapshot_cache: bool = True
    cdn_fallback: bool = False
    three: ThreeMode = "auto"
    background_start: bool = True
    service_worker: bool = True


@dataclass(frozen=True, slots=True)
class ClientDepsSection:
    dependencies: tuple[str, ...] = ()
    preload: tuple[str, ...] = ()
    wheelhouse: str | None = None


@dataclass(frozen=True, slots=True)
class ServerDepsSection:
    dependencies: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PyFrontConfig:
    """Validated runtime and client dependency configuration loaded from `pyfront.toml`."""

    app: AppSection
    runtime: RuntimeSection
    client: ClientDepsSection
    server: ServerDepsSection
    source_path: Path | None = None

    @property
    def project_dir(self) -> Path:
        return self.source_path.parent if self.source_path is not None else Path.cwd()


_REQ_HEAD_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def _norm_pkg(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _extract_pkg_name(spec: str) -> str:
    m = _REQ_HEAD_RE.match(spec)
    if not m:
        raise DependencyConfigError(f"Invalid requirement syntax: {spec!r}")
    return _norm_pkg(m.group(1))


def parse_pyfront_toml_data(
    raw: dict[str, Any],
    *,
    source_path: Path | None = None,
) -> PyFrontConfig:
    """Validate an already-parsed `pyfront.toml` mapping."""
    app_raw = raw.get("app", {})
    rt_raw = raw.get("runtime", {})
    cli_raw = raw.get("client", {})
    srv_raw = raw.get("server", {})

    for sec_name, sec_val in (
        ("app", app_raw),
        ("runtime", rt_raw),
        ("client", cli_raw),
        ("server", srv_raw),
    ):
        if not isinstance(sec_val, dict):
            raise DependencyConfigError(f"[{sec_name}] in pyfront.toml must be a TOML table.")

    app_sec = AppSection(
        name=str(app_raw.get("name", "pyfront-app")),
        title=str(app_raw["title"]) if app_raw.get("title") is not None else None,
        client_entry=(
            str(app_raw["client_entry"]) if app_raw.get("client_entry") is not None else None
        ),
    )

    py_ver = str(rt_raw.get("python", "3.14"))
    engine = str(rt_raw.get("engine", "pyodide")).lower()
    rt_ver = str(rt_raw.get("version", PYODIDE_VERSION))
    if engine != "pyodide":
        raise DependencyConfigError(
            f"Unsupported browser runtime engine {engine!r}; PyFront Phase G targets 'pyodide'."
        )
    if rt_ver != PYODIDE_VERSION:
        raise DependencyConfigError(
            f"Unsupported Pyodide version {rt_ver!r}; "
            f"pinned PyFront runtime is {PYODIDE_VERSION!r}."
        )
    if py_ver not in SUPPORTED_PYTHON_MINORS:
        raise DependencyConfigError(
            f"Unsupported runtime.python={py_ver!r}; expected one of "
            f"{sorted(SUPPORTED_PYTHON_MINORS)}."
        )

    raw_three = rt_raw.get("three", "auto")
    if isinstance(raw_three, bool):
        three_mode: ThreeMode = raw_three
    elif raw_three == "auto":
        three_mode = "auto"
    else:
        raise DependencyConfigError(
            f"Unsupported [runtime].three={raw_three!r}; expected 'auto', true, or false."
        )

    background_start = rt_raw.get("background_start", True)
    if not isinstance(background_start, bool):
        raise DependencyConfigError("[runtime].background_start must be a boolean.")
    service_worker = rt_raw.get("service_worker", True)
    if not isinstance(service_worker, bool):
        raise DependencyConfigError("[runtime].service_worker must be a boolean.")

    rt_sec = RuntimeSection(
        python=py_ver,
        engine=engine,
        version=rt_ver,
        snapshot_cache=bool(rt_raw.get("snapshot_cache", True)),
        cdn_fallback=bool(rt_raw.get("cdn_fallback", False)),
        three=three_mode,
        background_start=background_start,
        service_worker=service_worker,
    )

    raw_deps = cli_raw.get("dependencies", [])
    raw_preload = cli_raw.get("preload", [])
    if not isinstance(raw_deps, list) or not all(isinstance(x, str) for x in raw_deps):
        raise DependencyConfigError("[client].dependencies must be a list of strings.")
    if not isinstance(raw_preload, list) or not all(isinstance(x, str) for x in raw_preload):
        raise DependencyConfigError("[client].preload must be a list of strings.")

    for spec in raw_deps:
        pkg = _extract_pkg_name(spec)
        if pkg in SERVER_ONLY_PACKAGES:
            raise DependencyConfigError(
                f"Server-only dependency {spec!r} cannot be listed in [client].dependencies. "
                "Move backend packages to pyproject.toml or [server].dependencies."
            )

    wheelhouse = cli_raw.get("wheelhouse")
    cli_sec = ClientDepsSection(
        dependencies=tuple(raw_deps),
        preload=tuple(raw_preload),
        wheelhouse=str(wheelhouse) if wheelhouse is not None else None,
    )

    srv_deps = srv_raw.get("dependencies", [])
    if not isinstance(srv_deps, list) or not all(isinstance(x, str) for x in srv_deps):
        raise DependencyConfigError("[server].dependencies must be a list of strings.")
    srv_sec = ServerDepsSection(dependencies=tuple(srv_deps))

    return PyFrontConfig(
        app=app_sec,
        runtime=rt_sec,
        client=cli_sec,
        server=srv_sec,
        source_path=source_path,
    )


def load_pyfront_toml(path: Path) -> PyFrontConfig:
    """Read and validate a `pyfront.toml` file."""
    target = Path(path).resolve()
    if not target.is_file():
        raise FileNotFoundError(f"pyfront.toml not found at {target}")
    try:
        raw = tomllib.loads(target.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise DependencyConfigError(f"Invalid TOML in {target}: {exc}") from exc
    return parse_pyfront_toml_data(raw, source_path=target)


def find_pyfront_toml(start_dir: Path | None = None) -> Path | None:
    """Locate `pyfront.toml` in `start_dir` or its parents (within 3 ancestor levels)."""
    cur = (start_dir or Path.cwd()).resolve()
    if cur.is_file():
        cur = cur.parent
    for _ in range(4):
        candidate = cur / "pyfront.toml"
        if candidate.is_file():
            return candidate
        if cur.parent == cur:
            break
        cur = cur.parent
    return None
