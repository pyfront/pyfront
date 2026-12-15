"""AST-based browser feature detection for optional runtimes such as Three.js."""

from __future__ import annotations

import ast
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pyfront.browser_runtime.boundary import collect_client_bundle
from pyfront.browser_runtime.single_file import extract_single_file_client_bundle

from .models import DetectedFeatureMatch, DetectedFeatures

_THREE_MODULE_PREFIXES = (
    "pyfront.graphics3d",
    "pyfront.browser_runtime.client.graphics3d",
)
_THREE_TOP_SYMBOLS = frozenset({"View3D", "graphics3d"})


def _is_three_module_name(mod_name: str) -> bool:
    return any(mod_name == p or mod_name.startswith(f"{p}.") for p in _THREE_MODULE_PREFIXES)


class _ThreeAstScanner(ast.NodeVisitor):
    """Conservative AST scanner for executable Three.js imports and attribute accesses."""

    def __init__(self, module_name: str) -> None:
        self.module_name = module_name
        self.matches: list[DetectedFeatureMatch] = []
        self._pyfront_scopes: list[set[str]] = [set()]
        self._typing_scopes: list[set[str]] = [set()]
        self._type_checking_scopes: list[set[str]] = [{"TYPE_CHECKING"}]

    @property
    def _pyfront_aliases(self) -> set[str]:
        return self._pyfront_scopes[-1]

    @property
    def _typing_aliases(self) -> set[str]:
        return self._typing_scopes[-1]

    @property
    def _type_checking_names(self) -> set[str]:
        return self._type_checking_scopes[-1]

    def _push_scope(self) -> None:
        self._pyfront_scopes.append(set(self._pyfront_aliases))
        self._typing_scopes.append(set(self._typing_aliases))
        self._type_checking_scopes.append(set(self._type_checking_names))

    def _pop_scope(self) -> None:
        self._pyfront_scopes.pop()
        self._typing_scopes.pop()
        self._type_checking_scopes.pop()

    def _static_runtime_truth(self, expr: ast.AST) -> bool | None:
        """Return True/False only when an expression's runtime truthiness is statically known.

        Never evaluates arbitrary Python expressions; handles constants, `TYPE_CHECKING`
        guards, and boolean combinators (`not`, `and`, `or`) conservatively.
        """
        if isinstance(expr, ast.Name):
            if expr.id in self._type_checking_names:
                return False
            return None

        if isinstance(expr, ast.Attribute):
            if (
                isinstance(expr.value, ast.Name)
                and expr.value.id in self._typing_aliases
                and expr.attr == "TYPE_CHECKING"
            ):
                return False
            return None

        if isinstance(expr, ast.Constant):
            val = expr.value
            if isinstance(val, bool):
                return val
            if val is None:
                return False
            if isinstance(val, (int, float)):
                return val != 0
            if isinstance(val, (str, bytes)):
                return len(val) != 0
            return None

        if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
            sub = self._static_runtime_truth(expr.operand)
            return (not sub) if sub is not None else None

        if isinstance(expr, ast.BoolOp):
            if isinstance(expr.op, ast.And):
                all_true = True
                for item in expr.values:
                    sub = self._static_runtime_truth(item)
                    if sub is False:
                        return False
                    if sub is None:
                        all_true = False
                return True if all_true else None
            if isinstance(expr.op, ast.Or):
                all_false = True
                for item in expr.values:
                    sub = self._static_runtime_truth(item)
                    if sub is True:
                        return True
                    if sub is None:
                        all_false = False
                return False if all_false else None

        return None

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        for dec in node.decorator_list:
            self.visit(dec)
        self._push_scope()
        try:
            for stmt in node.body:
                self.visit(stmt)
        finally:
            self._pop_scope()

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        for dec in node.decorator_list:
            self.visit(dec)
        self._push_scope()
        try:
            for stmt in node.body:
                self.visit(stmt)
        finally:
            self._pop_scope()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for dec in node.decorator_list:
            self.visit(dec)
        for base in node.bases:
            self.visit(base)
        for kw in node.keywords:
            self.visit(kw.value)
        self._push_scope()
        try:
            for stmt in node.body:
                self.visit(stmt)
        finally:
            self._pop_scope()

    def visit_If(self, node: ast.If) -> None:
        self.visit(node.test)
        truth = self._static_runtime_truth(node.test)
        if truth is False:
            for stmt in node.orelse:
                self.visit(stmt)
            return
        if truth is True:
            for stmt in node.body:
                self.visit(stmt)
            return
        for stmt in node.body:
            self.visit(stmt)
        for stmt in node.orelse:
            self.visit(stmt)

    def visit_IfExp(self, node: ast.IfExp) -> None:
        self.visit(node.test)
        truth = self._static_runtime_truth(node.test)
        if truth is False:
            self.visit(node.orelse)
            return
        if truth is True:
            self.visit(node.body)
            return
        self.visit(node.body)
        self.visit(node.orelse)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if alias.name == "pyfront":
                self._pyfront_aliases.add(alias.asname or "pyfront")
            elif alias.name == "typing":
                self._typing_aliases.add(alias.asname or "typing")

            if _is_three_module_name(alias.name):
                self.matches.append(
                    DetectedFeatureMatch(
                        module=self.module_name,
                        line=node.lineno,
                        kind="import",
                        detail=f"import {alias.name}",
                    )
                )

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.level > 0:
            return
        mod = node.module or ""
        if mod == "typing":
            for alias in node.names:
                if alias.name == "TYPE_CHECKING":
                    self._type_checking_names.add(alias.asname or "TYPE_CHECKING")

        if _is_three_module_name(mod):
            imported = ", ".join(alias.name for alias in node.names)
            self.matches.append(
                DetectedFeatureMatch(
                    module=self.module_name,
                    line=node.lineno,
                    kind="import_from",
                    detail=f"from {mod} import {imported}",
                )
            )
            return

        if mod == "pyfront":
            for alias in node.names:
                if alias.name in _THREE_TOP_SYMBOLS:
                    self.matches.append(
                        DetectedFeatureMatch(
                            module=self.module_name,
                            line=node.lineno,
                            kind="import_from",
                            detail=f"from pyfront import {alias.name}",
                        )
                    )

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if (
            isinstance(node.value, ast.Name)
            and node.value.id in self._pyfront_aliases
            and node.attr in _THREE_TOP_SYMBOLS
        ):
            self.matches.append(
                DetectedFeatureMatch(
                    module=self.module_name,
                    line=node.lineno,
                    kind="attr_access",
                    detail=f"{node.value.id}.{node.attr}",
                )
            )
        self.generic_visit(node)


def detect_features_from_sources(sources: Mapping[str, str]) -> DetectedFeatures:
    """Detect Three.js requirements across already-validated client Python sources."""
    matches: list[DetectedFeatureMatch] = []
    scanned: list[str] = []

    for mod_name in sorted(sources):
        scanned.append(mod_name)
        tree = ast.parse(sources[mod_name], filename=mod_name)
        scanner = _ThreeAstScanner(mod_name)
        scanner.visit(tree)
        matches.extend(scanner.matches)

    if matches:
        first = matches[0]
        reason = (
            f"Detected executable 3D reference ({first.detail}) in "
            f"{first.module}:{first.line}"
        )
        return DetectedFeatures(
            needs_three=True,
            three_reason=reason,
            three_matches=tuple(matches),
            scanned_modules=tuple(scanned),
        )

    return DetectedFeatures(
        needs_three=False,
        three_reason=(
            "No executable Three.js (View3D/graphics3d) references detected in client AST."
        ),
        three_matches=(),
        scanned_modules=tuple(scanned),
    )


def detect_app_features(
    *,
    app_obj: Any = None,
    client_file: Path | None = None,
    client_files: Sequence[Path] = (),
    extra_forbidden: Sequence[str] = (),
    allowed_packages: Sequence[str] | None = None,
) -> DetectedFeatures:
    """Collect the validated client dependency graph and scan it for Three.js usage."""
    if app_obj is not None and getattr(app_obj, "runtime", "pyodide") == "legacy":
        return DetectedFeatures(
            needs_three=False,
            three_reason="Legacy runtime mode does not use browser Pyodide/Three.js.",
            three_matches=(),
            scanned_modules=(),
        )

    entry = client_file
    extra = list(client_files)
    if entry is None and app_obj is not None and getattr(app_obj, "client_file", None) is not None:
        entry = Path(app_obj.client_file)
        if not extra:
            extra = [Path(p) for p in getattr(app_obj, "client_files", ())]

    if entry is not None:
        _, bundle = collect_client_bundle(
            entry,
            extra_files=extra,
            extra_forbidden=extra_forbidden,
            allowed_packages=allowed_packages,
        )
        return detect_features_from_sources(bundle)

    if app_obj is not None and getattr(app_obj, "pages", None):
        _, bundle, _ = extract_single_file_client_bundle(
            app_obj,
            extra_forbidden=extra_forbidden,
            allowed_packages=allowed_packages,
        )
        return detect_features_from_sources(bundle)

    return DetectedFeatures(
        needs_three=False,
        three_reason="No browser client entry module specified for AST feature detection.",
        three_matches=(),
        scanned_modules=(),
    )
