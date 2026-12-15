"""Typed immutable models and structured reports for PyFront provisioning."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

ThreePreference = Literal["auto"] | bool
VerificationMethod = Literal["none", "fast_cache_check", "sha256", "metadata", "lockfile"]
StepTag = Literal[
    "check",
    "cache",
    "download",
    "verify",
    "skip",
    "warn",
    "error",
    "ready",
    "plan",
]


class ProvisionMode(StrEnum):
    """Lockfile and dependency resolution strategy during provisioning."""

    AUTO = "auto"
    LOCKED = "locked"
    FROZEN = "frozen"


class ResourceState(StrEnum):
    """Observed or resulting state of a provisioned resource."""

    READY = "ready"
    REUSED = "reused"
    DOWNLOADED = "downloaded"
    MISSING = "missing"
    CORRUPT = "corrupt"
    SKIPPED = "skipped"
    FAILED = "failed"
    DRIFT = "drift"


class ProvisioningError(RuntimeError):
    """Typed provisioning failure carrying stage and remediation hints."""

    def __init__(
        self,
        message: str,
        *,
        stage: str | None = None,
        remediation: str | None = None,
    ) -> None:
        super().__init__(message)
        self.stage = stage
        self.remediation = remediation


class LockAcquisitionTimeoutError(ProvisioningError):
    """Raised when an exclusive cross-process cache lock cannot be acquired in time."""

    def __init__(
        self,
        message: str,
        *,
        resource: str,
        lock_path: Path,
        timeout: float,
    ) -> None:
        super().__init__(
            message,
            stage="lock",
            remediation=(
                f"Wait for the active PyFront process holding {lock_path} to finish, "
                "or pass a higher lock timeout."
            ),
        )
        self.resource = resource
        self.lock_path = lock_path
        self.timeout = timeout


@dataclass(frozen=True, slots=True)
class ProvisionOptions:
    """Explicit configuration options controlling provisioning behavior."""

    mode: ProvisionMode = ProvisionMode.AUTO
    offline: bool = False
    force: bool = False
    project_cache: bool = False
    three: ThreePreference | None = None
    pyodide_dir: Path | None = None
    three_dir: Path | None = None
    wheelhouse_dir: Path | None = None
    package_cache_dir: Path | None = None
    lock_timeout_seconds: float = 60.0
    pyodide_archive: Path | None = None
    three_archive: Path | None = None
    pyodide_source_url: str | None = None
    three_source_url: str | None = None
    pyodide_package_base_url: str | None = None
    verify_tarball_sha512: bool = True
    strict_host_deps: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": str(self.mode),
            "offline": self.offline,
            "force": self.force,
            "project_cache": self.project_cache,
            "three": self.three,
            "pyodide_dir": str(self.pyodide_dir) if self.pyodide_dir is not None else None,
            "three_dir": str(self.three_dir) if self.three_dir is not None else None,
            "wheelhouse_dir": str(self.wheelhouse_dir) if self.wheelhouse_dir is not None else None,
            "package_cache_dir": (
                str(self.package_cache_dir) if self.package_cache_dir is not None else None
            ),
            "lock_timeout_seconds": self.lock_timeout_seconds,
            "verify_tarball_sha512": self.verify_tarball_sha512,
            "strict_host_deps": self.strict_host_deps,
        }


@dataclass(frozen=True, slots=True)
class DetectedFeatureMatch:
    """Single AST match indicating browser feature usage inside client code."""

    module: str
    line: int
    kind: Literal["import", "import_from", "attr_access"]
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "module": self.module,
            "line": self.line,
            "kind": self.kind,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class DetectedFeatures:
    """Summary of browser-side optional runtime features detected from client code."""

    needs_three: bool
    three_reason: str
    three_matches: tuple[DetectedFeatureMatch, ...] = ()
    scanned_modules: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "needs_three": self.needs_three,
            "three_reason": self.three_reason,
            "three_matches": [m.to_dict() for m in self.three_matches],
            "scanned_modules": list(self.scanned_modules),
        }


@dataclass(frozen=True, slots=True)
class HostDependencyIssue:
    """Read-only diagnostic status for one `[server].dependencies` entry."""

    requirement: str
    package: str
    status: Literal["ok", "missing", "incompatible", "unknown"]
    installed_version: str | None = None
    message: str = ""
    remediation: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "requirement": self.requirement,
            "package": self.package,
            "status": self.status,
            "installed_version": self.installed_version,
            "message": self.message,
            "remediation": self.remediation,
        }


@dataclass(frozen=True, slots=True)
class ResourceStatus:
    """Detailed status and verification outcome for a single provisioned resource."""

    name: str
    required: bool
    state: ResourceState
    version: str | None = None
    path: str | None = None
    verified: bool = False
    verification_method: VerificationMethod = "none"
    downloaded: bool = False
    reused: bool = False
    details: tuple[str, ...] = ()
    remediation: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "required": self.required,
            "state": str(self.state),
            "version": self.version,
            "path": self.path,
            "verified": self.verified,
            "verification_method": self.verification_method,
            "downloaded": self.downloaded,
            "reused": self.reused,
            "details": list(self.details),
            "remediation": self.remediation,
        }


@dataclass(frozen=True, slots=True)
class ProvisionStepResult:
    """One recorded step executed (or planned) during provisioning."""

    step: str
    tag: StepTag
    message: str
    ok: bool = True
    elapsed_ms: float = 0.0
    remediation: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "step": self.step,
            "tag": self.tag,
            "message": self.message,
            "ok": self.ok,
            "elapsed_ms": round(self.elapsed_ms, 3),
            "remediation": self.remediation,
        }


@dataclass(frozen=True, slots=True)
class ProvisionReport:
    """Complete JSON-serializable result of planning or executing provisioning."""

    ok: bool
    planned_only: bool
    mode: ProvisionMode
    offline: bool
    project_dir: str
    config_path: str | None
    features: DetectedFeatures
    resources: tuple[ResourceStatus, ...] = field(default_factory=tuple)
    host_dependencies: tuple[HostDependencyIssue, ...] = field(default_factory=tuple)
    steps: tuple[ProvisionStepResult, ...] = field(default_factory=tuple)
    errors: tuple[str, ...] = field(default_factory=tuple)
    remediations: tuple[str, ...] = field(default_factory=tuple)
    elapsed_ms: float = 0.0

    @property
    def has_host_dependency_issues(self) -> bool:
        return any(item.status != "ok" for item in self.host_dependencies)

    @property
    def is_ready(self) -> bool:
        if not self.ok:
            return False
        for res in self.resources:
            if not res.required:
                continue
            if not res.verified or res.state not in (
                ResourceState.READY,
                ResourceState.REUSED,
                ResourceState.DOWNLOADED,
            ):
                return False
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "ready": self.is_ready,
            "planned_only": self.planned_only,
            "mode": str(self.mode),
            "offline": self.offline,
            "project_dir": self.project_dir,
            "config_path": self.config_path,
            "features": self.features.to_dict(),
            "resources": [r.to_dict() for r in self.resources],
            "host_dependencies": [h.to_dict() for h in self.host_dependencies],
            "steps": [s.to_dict() for s in self.steps],
            "errors": list(self.errors),
            "remediations": list(self.remediations),
            "elapsed_ms": round(self.elapsed_ms, 3),
        }

    def to_json(self, *, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)
