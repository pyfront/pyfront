"""PyFront Phase G2 runtime & browser-client dependency management."""

from .cache import (
    PackageDiagnostics,
    default_package_cache_dir,
    fetch_client_packages,
    verify_client_packages,
)
from .config import (
    AppSection,
    ClientDepsSection,
    DependencyConfigError,
    PyFrontConfig,
    RuntimeSection,
    ServerDepsSection,
    find_pyfront_toml,
    load_pyfront_toml,
)
from .resolver import (
    IncompatiblePackageError,
    LockedPackage,
    PyFrontLock,
    build_pyodide_lock_payload,
    load_lockfile,
    locked_import_names,
    normalize_package_name,
    parse_requirement,
    resolve_client_dependencies,
    write_lockfile,
)

__all__ = [
    "AppSection",
    "ClientDepsSection",
    "DependencyConfigError",
    "IncompatiblePackageError",
    "LockedPackage",
    "PackageDiagnostics",
    "PyFrontConfig",
    "PyFrontLock",
    "RuntimeSection",
    "ServerDepsSection",
    "build_pyodide_lock_payload",
    "default_package_cache_dir",
    "fetch_client_packages",
    "find_pyfront_toml",
    "load_lockfile",
    "load_pyfront_toml",
    "locked_import_names",
    "normalize_package_name",
    "parse_requirement",
    "resolve_client_dependencies",
    "verify_client_packages",
    "write_lockfile",
]
