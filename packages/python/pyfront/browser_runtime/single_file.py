"""Explicit AST extractor & boundary validator for single-file `@app.page` apps."""

from __future__ import annotations

import ast
import inspect
import sys
import textwrap
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from pyfront.browser_runtime.boundary import (
    DEFAULT_FORBIDDEN_MODULES,
    ExecutionBoundaryError,
    _check_undeclared_third_party_imports,
    _decorator_name,
    _is_forbidden_module,
    validate_client_source,
)


def client_marker(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Explicitly mark a function or class as browser-executed client Python (`@pf.client`)."""
    fn.__dict__["__pyfront_target__"] = "client"
    return fn


def _is_client_decorator(dec: ast.AST) -> bool:
    name = _decorator_name(dec)
    return name in ("client", "pf.client", "pyfront.client")


def _is_page_decorator(dec: ast.AST) -> bool:
    name = _decorator_name(dec)
    return name == "page" or name.endswith(".page")


def _is_server_decorator(dec: ast.AST) -> bool:
    name = _decorator_name(dec)
    return name in ("server", "app.server", "pf.server", "pyfront.server") or name.endswith(
        ".server"
    )


def _strip_decorator(
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef,
    predicate: Callable[[ast.AST], bool],
) -> ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef:
    copied = ast.fix_missing_locations(
        type(node)(
            **{
                field: getattr(node, field)
                for field in node._fields
                if field != "decorator_list"
            },
            decorator_list=[d for d in node.decorator_list if not predicate(d)],
        )
    )
    ast.copy_location(copied, node)
    return copied


def _collect_safe_import_src(
    node: ast.Import | ast.ImportFrom,
    *,
    allowed_packages: frozenset[str],
    extra_forbidden: frozenset[str],
) -> str | None:
    forbidden = DEFAULT_FORBIDDEN_MODULES | extra_forbidden
    builtin_ok = {"pyfront", "js", "pyodide", "pyodide_js"} | (
        sys.stdlib_module_names - DEFAULT_FORBIDDEN_MODULES
    )
    if isinstance(node, ast.Import):
        kept_aliases: list[ast.alias] = []
        for alias in node.names:
            top = alias.name.split(".", 1)[0]
            if _is_forbidden_module(alias.name, forbidden) is not None:
                continue
            if top in builtin_ok or top in allowed_packages:
                kept_aliases.append(alias)
        if not kept_aliases:
            return None
        clone = ast.Import(names=kept_aliases)
        ast.copy_location(clone, node)
        return ast.unparse(clone)

    mod = node.module or ""
    if node.level > 0 or not mod:
        return None
    if _is_forbidden_module(mod, forbidden) is not None:
        return None
    top = mod.split(".", 1)[0]
    if top not in builtin_ok and top not in allowed_packages:
        return None
    if mod == "pyfront":
        kept = [a for a in node.names if a.name not in ("App", "server", "cli")]
        if not kept:
            return None
        clone = ast.ImportFrom(module=mod, names=kept, level=0)
        ast.copy_location(clone, node)
        return ast.unparse(clone)
    if mod.startswith(
        ("pyfront.browser_runtime", "pyfront.server", "pyfront.cli", "pyfront.deps", "pyfront.core")
    ):
        return None
    return ast.unparse(node)


def extract_single_file_client_bundle(
    app_config: Any,
    *,
    extra_forbidden: Sequence[str] = (),
    allowed_packages: Sequence[str] | None = None,
) -> tuple[str, dict[str, str], str]:
    """Extract validated browser-side client code from `@app.page` & `@pf.client` definitions.

    Server-only imports, top-level server secrets, and `@app.server` functions remain strictly on
    the CPython server and are never included in the generated client bundle.
    """
    if not getattr(app_config, "pages", None):
        raise ValueError(
            "Single-file Pyodide app requires at least one `@app.page(...)` or `client_file=...`."
        )

    pages: dict[str, Callable[..., Any]] = dict(app_config.pages)
    server_names = set(getattr(app_config, "server_handlers", {}).keys())

    # Group source modules containing registered @app.page handlers
    source_files: dict[Path, list[tuple[str, str]]] = {}
    for route_path, fn in pages.items():
        raw_file = inspect.getsourcefile(fn)
        if raw_file is None:
            raise ExecutionBoundaryError(
                file_path="<single-file>",
                line=1,
                reason=f"Cannot locate Python source file for @app.page handler {fn.__name__!r}.",
            )
        resolved = Path(raw_file).resolve()
        source_files.setdefault(resolved, []).append((route_path, fn.__name__))

    if len(source_files) != 1:
        raise ValueError(
            "All `@app.page` handlers in single-file mode must live in one app module; "
            "use `client_file=...` for multi-file modular client packages."
        )

    src_path, page_entries = next(iter(source_files.items()))
    page_fn_names = {fn_name for _, fn_name in page_entries}
    src_text = src_path.read_text(encoding="utf-8")
    tree = ast.parse(src_text, filename=str(src_path))

    allowed_set = frozenset(allowed_packages or ())
    extra_forb_set = frozenset(extra_forbidden)

    future_lines: list[str] = []
    import_lines: list[str] = ["import pyfront as pf"]
    client_chunks: list[str] = []
    extracted_fn_names: set[str] = set()
    server_fn_ast_names: set[str] = set(server_names)

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if any(_is_server_decorator(d) for d in node.decorator_list):
                server_fn_ast_names.add(node.name)
                continue
            if node.name in page_fn_names:
                cleaned = _strip_decorator(node, _is_page_decorator)
                client_chunks.append(ast.unparse(cleaned))
                extracted_fn_names.add(node.name)
            elif any(_is_client_decorator(d) for d in node.decorator_list):
                cleaned = _strip_decorator(node, _is_client_decorator)
                client_chunks.append(ast.unparse(cleaned))
                extracted_fn_names.add(node.name)
        elif isinstance(node, ast.ClassDef):
            if any(_is_client_decorator(d) for d in node.decorator_list):
                cleaned = _strip_decorator(node, _is_client_decorator)
                client_chunks.append(ast.unparse(cleaned))
                extracted_fn_names.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            if isinstance(node, ast.ImportFrom) and node.module == "__future__":
                f_line = ast.unparse(node)
                if f_line not in future_lines:
                    future_lines.append(f_line)
                continue
            line = _collect_safe_import_src(
                node, allowed_packages=allowed_set, extra_forbidden=extra_forb_set
            )
            if line and line not in import_lines:
                import_lines.append(line)

    # Support factory-created @app.page handlers (e.g. test helpers returning App) cleanly
    for _route_path, fn in pages.items():
        if fn.__name__ in extracted_fn_names:
            continue
        dedented = textwrap.dedent(inspect.getsource(fn))
        sub_tree = ast.parse(dedented, filename=str(src_path))
        for s_node in sub_tree.body:
            if isinstance(s_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                cleaned = _strip_decorator(s_node, _is_page_decorator)
                client_chunks.append(ast.unparse(cleaned))
                extracted_fn_names.add(fn.__name__)

    # Reject any accidental direct calls or references inside client code to @app.server functions.
    extracted_body = "\n\n".join([*future_lines, *import_lines, *client_chunks])
    extracted_tree = validate_client_source(
        extracted_body, str(src_path), extra_forbidden=extra_forbidden
    )
    if allowed_packages is not None:
        _check_undeclared_third_party_imports(
            extracted_tree,
            file_path=src_path,
            base_dir=src_path.parent,
            allowed_packages=allowed_set,
        )

    for sub in ast.walk(extracted_tree):
        if isinstance(sub, ast.Name) and sub.id in server_fn_ast_names:
            raise ExecutionBoundaryError(
                file_path=str(src_path),
                line=sub.lineno,
                reason=(
                    f"Browser page/client function cannot reference server handler {sub.id!r} "
                    f"directly; invoke it asynchronously via `await pf.rpc({sub.id!r}, ...)`."
                ),
            )

    route_lines = ["_pf_router = pf.Router()"]
    for route_path, fn_name in page_entries:
        route_lines.append(f"_pf_router.add_route({route_path!r}, {fn_name})")
    route_lines.append("")
    route_lines.append("def __pyfront_entry__() -> pf.VNode:")
    route_lines.append("    return _pf_router()")

    final_src = f"{extracted_body}\n\n" + "\n".join(route_lines) + "\n"
    return "user_client", {"user_client.py": final_src}, "__pyfront_entry__"
