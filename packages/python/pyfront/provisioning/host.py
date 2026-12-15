"""Read-only diagnostics for `[server].dependencies` in the active Python host environment."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from importlib import metadata

from pyfront.deps.resolver import (
    IncompatiblePackageError,
    _strip_marker,
    _version_matches,
    parse_requirement,
)

from .models import HostDependencyIssue


def check_host_dependencies(requirements: Sequence[str]) -> tuple[HostDependencyIssue, ...]:
    """Validate `[server].dependencies` against installed distribution metadata only.

    Never executes `pip`, `uv`, or subprocess installers, and never mutates the environment.
    """
    issues: list[HostDependencyIssue] = []

    for raw_spec in requirements:
        spec = raw_spec.strip()
        if not spec:
            continue

        _head, marker = _strip_marker(spec)
        if marker:
            issues.append(
                HostDependencyIssue(
                    requirement=spec,
                    package=spec.split(";", 1)[0].strip(),
                    status="unknown",
                    installed_version=None,
                    message=(
                        f"Environment marker {marker!r} in server dependency {spec!r} "
                        "cannot be evaluated reliably without PEP 508 marker support."
                    ),
                    remediation="Verify host packages with `uv sync` or `python -m pip check`.",
                )
            )
            continue

        try:
            req = parse_requirement(spec)
        except IncompatiblePackageError as exc:
            issues.append(
                HostDependencyIssue(
                    requirement=spec,
                    package=spec,
                    status="unknown",
                    installed_version=None,
                    message=f"Could not parse server requirement {spec!r}: {exc}",
                    remediation="Check `[server].dependencies` in pyfront.toml and run `uv sync`.",
                )
            )
            continue

        try:
            installed_ver = metadata.version(req.name)
        except metadata.PackageNotFoundError:
            issues.append(
                HostDependencyIssue(
                    requirement=spec,
                    package=req.name,
                    status="missing",
                    installed_version=None,
                    message=(
                        f"Server package {req.name!r} is not installed in the active Python "
                        f"environment ({sys.executable})."
                    ),
                    remediation=(
                        f"Install host dependencies with `uv sync` or "
                        f"`python -m pip install -e .` (missing {spec})."
                    ),
                )
            )
            continue

        if req.clauses and not _version_matches(installed_ver, req.clauses):
            issues.append(
                HostDependencyIssue(
                    requirement=spec,
                    package=req.name,
                    status="incompatible",
                    installed_version=installed_ver,
                    message=(
                        f"Installed {req.name}=={installed_ver} does not satisfy "
                        f"declared requirement {spec!r}."
                    ),
                    remediation=(
                        f"Update host dependencies with `uv sync` or "
                        f"`python -m pip install {spec!r}`."
                    ),
                )
            )
            continue

        issues.append(
            HostDependencyIssue(
                requirement=spec,
                package=req.name,
                status="ok",
                installed_version=installed_ver,
                message=f"Installed {req.name}=={installed_ver} satisfies {spec!r}.",
                remediation=None,
            )
        )

    return tuple(issues)
