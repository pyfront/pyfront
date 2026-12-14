"""Static AST validation and recursive client module dependency discovery."""

from __future__ import annotations

import ast
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

DEFAULT_FORBIDDEN_MODULES: frozenset[str] = frozenset(
    {
        "sqlite3",
        "psycopg",
        "psycopg2",
        "asyncpg",
        "pymysql",
        "MySQLdb",
        "sqlalchemy",
        "pymongo",
        "redis",
        "boto3",
        "botocore",
        "starlette",
        "fastapi",
        "uvicorn",
        "anyio",
        "subprocess",
        "multiprocessing",
        "ctypes",
        "socket",
        "ssl",
        "dotenv",
        "python_dotenv",
        "pyfront.server",
        "pyfront.cli",
        "pyfront.browser_runtime.server",
        "pyfront.browser_runtime.boundary",
        "pyfront.browser_runtime.assets",
    }
)


@dataclass(slots=True)
class ExecutionBoundaryError(Exception):
    """Raised when browser-target Python code violates client/server or import boundaries."""

    file_path: str
    line: int
    reason: str

    def __str__(self) -> str:
        return f"ExecutionBoundaryError ({self.file_path}:{self.line}): {self.reason}"


def _is_forbidden_module(mod_name: str, forbidden: frozenset[str]) -> str | None:
    if not mod_name:
        return None
    for blocked in forbidden:
        if mod_name == blocked or mod_name.startswith(f"{blocked}."):
            return blocked
    return None


def _decorator_name(node: ast.AST) -> str:
    if isinstance(node, ast.Call):
        return _decorator_name(node.func)
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _decorator_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return ""


def validate_client_source(
    source: str,
    filename: str = "<client>",
    *,
    extra_forbidden: Sequence[str] = (),
) -> ast.Module:
    """Validate that a client Python source file obeys browser execution boundaries."""
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError as exc:
        raise ExecutionBoundaryError(
            file_path=filename,
            line=exc.lineno or 1,
            reason=f"Syntax error in client Python file: {exc.msg}",
        ) from exc

    forbidden = DEFAULT_FORBIDDEN_MODULES | frozenset(extra_forbidden)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                hit = _is_forbidden_module(alias.name, forbidden)
                if hit is not None:
                    raise ExecutionBoundaryError(
                        file_path=filename,
                        line=node.lineno,
                        reason=(
                            f"Server-only module {alias.name!r} cannot be imported in browser "
                            f"client code (matches {hit!r}). Move this logic to @app.server."
                        ),
                    )
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            hit = _is_forbidden_module(mod, forbidden)
            if hit is not None:
                raise ExecutionBoundaryError(
                    file_path=filename,
                    line=node.lineno,
                    reason=(
                        f"Server-only module {mod!r} cannot be imported in browser "
                        f"client code (matches {hit!r}). Move this logic to @app.server."
                    ),
                )
            if mod == "pyfront":
                for alias in node.names:
                    if alias.name in ("server", "cli", "App"):
                        raise ExecutionBoundaryError(
                            file_path=filename,
                            line=node.lineno,
                            reason=(
                                f"Server symbol 'pyfront.{alias.name}' cannot be imported in "
                                "browser client code. Use @app.server on the backend."
                            ),
                        )
        elif isinstance(node, ast.Attribute):
            if (
                isinstance(node.value, ast.Name)
                and node.value.id == "os"
                and node.attr in ("environ", "getenv")
            ):
                raise ExecutionBoundaryError(
                    file_path=filename,
                    line=node.lineno,
                    reason=(
                        f"Environment secret access 'os.{node.attr}' is forbidden in browser "
                        "client code. Read secrets inside @app.server callbacks."
                    ),
                )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                dname = _decorator_name(dec)
                if dname in ("server", "app.server", "pf.server", "pyfront.server"):
                    raise ExecutionBoundaryError(
                        file_path=filename,
                        line=node.lineno,
                        reason=(
                            f"Decorator @{dname} cannot be declared inside browser client code "
                            f"(function {node.name!r}). Move @app.server to server modules."
                        ),
                    )
    return tree


def _resolve_module_on_disk(base_dir: Path, mod_parts: list[str]) -> Path | None:
    if not mod_parts or any(p in ("", ".", "..") for p in mod_parts):
        return None
    candidate_file = (base_dir / Path(*mod_parts)).with_suffix(".py")
    if candidate_file.is_file():
        return candidate_file.resolve()
    candidate_pkg = base_dir / Path(*mod_parts) / "__init__.py"
    if candidate_pkg.is_file():
        return candidate_pkg.resolve()
    return None


def _extract_local_imports(
    tree: ast.Module,
    *,
    current_file: Path,
    base_dir: Path,
) -> list[tuple[int, Path]]:
    """Return resolved local client file imports discovered inside AST."""
    deps: list[tuple[int, Path]] = []
    try:
        rel_parts = current_file.relative_to(base_dir).parts
    except ValueError:
        rel_parts = (current_file.name,)

    pkg_parts = list(rel_parts[:-1])

    def _add_if_resolved(lineno: int, target: Path | None, *, required: bool, desc: str) -> None:
        if target is None:
            if required:
                raise ExecutionBoundaryError(
                    file_path=str(current_file),
                    line=lineno,
                    reason=f"Missing local client module {desc!r}.",
                )
            return
        if not target.is_relative_to(base_dir):
            raise ExecutionBoundaryError(
                file_path=str(current_file),
                line=lineno,
                reason=f"Client import {desc!r} escapes client root directory {base_dir}.",
            )
        deps.append((lineno, target))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                top = parts[0]
                if (
                    top in ("pyfront", "js", "pyodide", "pyodide_js")
                    or top in sys.stdlib_module_names
                ):
                    continue
                target = _resolve_module_on_disk(base_dir, parts)
                _add_if_resolved(node.lineno, target, required=False, desc=alias.name)

        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                up = node.level - 1
                if up > len(pkg_parts):
                    raise ExecutionBoundaryError(
                        file_path=str(current_file),
                        line=node.lineno,
                        reason="Relative import escapes client root package.",
                    )
                anchor = pkg_parts[: len(pkg_parts) - up] if up > 0 else list(pkg_parts)
                mod_parts = anchor + (node.module.split(".") if node.module else [])
                target = _resolve_module_on_disk(base_dir, mod_parts)
                if target is not None:
                    _add_if_resolved(
                        node.lineno, target, required=True, desc=f".{node.module or ''}"
                    )
                    if target.name == "__init__.py":
                        for alias in node.names:
                            sub_target = _resolve_module_on_disk(
                                base_dir, mod_parts + [alias.name]
                            )
                            if sub_target is not None:
                                _add_if_resolved(
                                    node.lineno,
                                    sub_target,
                                    required=True,
                                    desc=f"{'.'.join(mod_parts)}.{alias.name}",
                                )
                else:
                    found_any = False
                    for alias in node.names:
                        sub_target = _resolve_module_on_disk(base_dir, mod_parts + [alias.name])
                        if sub_target is not None:
                            found_any = True
                            _add_if_resolved(
                                node.lineno,
                                sub_target,
                                required=True,
                                desc=f".{alias.name}",
                            )
                    if not found_any:
                        _add_if_resolved(
                            node.lineno,
                            None,
                            required=True,
                            desc=f"{'.' * node.level}{node.module or ''}",
                        )
            else:
                mod = node.module or ""
                parts = mod.split(".") if mod else []
                top = parts[0] if parts else ""
                if (
                    top in ("pyfront", "js", "pyodide", "pyodide_js")
                    or top in sys.stdlib_module_names
                ):
                    continue
                target = _resolve_module_on_disk(base_dir, parts)
                _add_if_resolved(node.lineno, target, required=False, desc=mod)
                if target is not None and target.name == "__init__.py":
                    for alias in node.names:
                        sub_target = _resolve_module_on_disk(base_dir, parts + [alias.name])
                        if sub_target is not None:
                            _add_if_resolved(
                                node.lineno,
                                sub_target,
                                required=False,
                                desc=f"{mod}.{alias.name}",
                            )
    return deps


def _check_undeclared_third_party_imports(
    tree: ast.Module,
    *,
    file_path: Path,
    base_dir: Path,
    allowed_packages: frozenset[str],
) -> None:
    builtin_ok = {"pyfront", "js", "pyodide", "pyodide_js"} | sys.stdlib_module_names
    for node in ast.walk(tree):
        top = ""
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".", 1)[0]
                if top in builtin_ok or top in allowed_packages:
                    continue
                if _resolve_module_on_disk(base_dir, alias.name.split(".")) is not None:
                    continue
                raise ExecutionBoundaryError(
                    file_path=str(file_path),
                    line=node.lineno,
                    reason=(
                        f"Undeclared third-party package {top!r} in browser code. "
                        "Declare it under [client].dependencies in pyfront.toml and lock it."
                    ),
                )
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            mod = node.module or ""
            top = mod.split(".", 1)[0]
            if not top or top in builtin_ok or top in allowed_packages:
                continue
            if _resolve_module_on_disk(base_dir, mod.split(".")) is not None:
                continue
            raise ExecutionBoundaryError(
                file_path=str(file_path),
                line=node.lineno,
                reason=(
                    f"Undeclared third-party package {top!r} in browser code. "
                    "Declare it under [client].dependencies in pyfront.toml and lock it."
                ),
            )


def collect_client_bundle(
    entry_file: Path,
    *,
    extra_files: Sequence[Path] = (),
    extra_forbidden: Sequence[str] = (),
    allowed_packages: Sequence[str] | None = None,
) -> tuple[str, dict[str, str]]:
    """Build and boundary-validate the full client Python dependency graph."""
    entry_path = Path(entry_file).resolve()
    if not entry_path.is_file():
        raise FileNotFoundError(f"Client entry file not found: {entry_path}")

    base_dir = entry_path.parent
    bundle: dict[str, str] = {}
    visiting: list[Path] = []
    visited: set[Path] = set()

    def _visit(file_path: Path, *, is_entry: bool = False) -> None:
        resolved = file_path.resolve()
        if resolved in visiting:
            cycle = " -> ".join(p.name for p in [*visiting, resolved])
            raise ExecutionBoundaryError(
                file_path=str(resolved),
                line=1,
                reason=f"Circular import detected in client code: {cycle}",
            )
        if resolved in visited:
            return

        visiting.append(resolved)
        try:
            src = resolved.read_text(encoding="utf-8")
            tree = validate_client_source(src, str(resolved), extra_forbidden=extra_forbidden)
            if allowed_packages is not None:
                _check_undeclared_third_party_imports(
                    tree,
                    file_path=resolved,
                    base_dir=base_dir,
                    allowed_packages=frozenset(allowed_packages),
                )
            if is_entry and resolved == entry_path and not (base_dir / "__init__.py").is_file():
                rel_key = "user_client.py"
            else:
                try:
                    rel_key = resolved.relative_to(base_dir).as_posix()
                except ValueError:
                    rel_key = resolved.name

            bundle[rel_key] = src

            # Ensure parent package __init__.py files inside base_dir are also included
            if resolved.is_relative_to(base_dir):
                rel_parts = resolved.relative_to(base_dir).parts
                stop = len(rel_parts) - 1 if resolved.name == "__init__.py" else len(rel_parts)
                for idx in range(1, stop):
                    init_file = base_dir.joinpath(*rel_parts[:idx], "__init__.py")
                    if init_file.is_file():
                        ir = init_file.resolve()
                        if ir != resolved and ir not in visited and ir not in visiting:
                            _visit(init_file)

            for _lineno, dep_path in _extract_local_imports(
                tree, current_file=resolved, base_dir=base_dir
            ):
                _visit(dep_path)
        finally:
            visiting.pop()
        visited.add(resolved)

    _visit(entry_path, is_entry=True)
    for extra in extra_files:
        ep = Path(extra).resolve()
        if not ep.is_file():
            raise FileNotFoundError(f"Client extra module not found: {ep}")
        _visit(ep)

    entry_module = entry_path.stem if (base_dir / "__init__.py").is_file() else "user_client"
    return entry_module, bundle


def collect_client_files(
    entry_file: Path,
    *,
    extra_files: Sequence[Path] = (),
    extra_forbidden: Sequence[str] = (),
) -> dict[str, str]:
    """Read and recursively boundary-validate all client Python files."""
    _, files = collect_client_bundle(
        entry_file, extra_files=extra_files, extra_forbidden=extra_forbidden
    )
    return files
