"""Cross-process exclusive advisory file locking for PyFront caches."""

from __future__ import annotations

import contextlib
import errno
import hashlib
import os
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .models import LockAcquisitionTimeoutError

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl


def default_lock_dir() -> Path:
    """Return the shared per-user OS cache directory for PyFront lock files."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return (base / "pyfront" / "locks").resolve()
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".cache")
    return (base / "pyfront" / "locks").resolve()


def _sanitize_resource_name(resource: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", resource).strip("._")
    digest = hashlib.sha256(resource.encode("utf-8")).hexdigest()[:10]
    if not cleaned:
        return f"resource-{digest}"
    if cleaned != resource or len(cleaned) > 80:
        return f"{cleaned[:64]}-{digest}"
    return cleaned


def resource_lock_path(resource: str, *, lock_dir: Path | None = None) -> Path:
    """Map a logical resource identifier (e.g. `pyodide-314.0.8`) to a lockfile path."""
    base = (lock_dir or default_lock_dir()).resolve()
    return base / f"{_sanitize_resource_name(resource)}.lock"


class CacheLock:
    """Cross-process exclusive lock using OS kernel locks (`msvcrt` on Windows, `flock` POSIX).

    Lock files live in the shared PyFront cache directory so multiple projects coordinate
    safely without polluting project trees. Lock files are intentionally kept on disk after
    release to avoid POSIX inode-unlink races and Windows open-handle errors; the OS kernel
    automatically releases locks when a process exits or crashes, preventing stale-lock deadlocks.
    """

    def __init__(
        self,
        resource: str,
        *,
        timeout: float = 60.0,
        poll_interval: float = 0.05,
        lock_dir: Path | None = None,
        on_wait: Callable[[str], None] | None = None,
    ) -> None:
        self.resource = resource
        self.timeout = max(0.0, float(timeout))
        self.poll_interval = max(0.005, float(poll_interval))
        self.lock_path = resource_lock_path(resource, lock_dir=lock_dir)
        self._on_wait = on_wait
        self._fd: int | None = None
        self._acquired = False
        self.waited = False
        self.wait_seconds = 0.0

    def _try_lock(self, fd: int) -> bool:
        if sys.platform == "win32":
            # Lock 1 byte at offset 0. Seeking first guarantees deterministic byte locking.
            os.lseek(fd, 0, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                return True
            except OSError as exc:
                if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK, 36):
                    return False
                # WinError 33 (ERROR_LOCK_VIOLATION) maps to EACCES or PermissionError on Python/NT.
                if getattr(exc, "winerror", None) in (32, 33):
                    return False
                raise
        else:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
            except BlockingIOError:
                return False
            except OSError as exc:
                if exc.errno in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
                    return False
                raise

    def _unlock(self, fd: int) -> None:
        if sys.platform == "win32":
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(fd, fcntl.LOCK_UN)

    def acquire(self) -> CacheLock:
        if self._acquired:
            return self
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_CREAT | os.O_RDWR
        fd = os.open(str(self.lock_path), flags, 0o600)
        start = time.monotonic()
        deadline = start + self.timeout
        notified = False
        try:
            while True:
                if self._try_lock(fd):
                    self._fd = fd
                    self._acquired = True
                    self.wait_seconds = time.monotonic() - start
                    return self

                now = time.monotonic()
                if now >= deadline:
                    raise LockAcquisitionTimeoutError(
                        f"Timed out after {self.timeout:.2f}s waiting for lock on "
                        f"{self.resource!r} ({self.lock_path}).",
                        resource=self.resource,
                        lock_path=self.lock_path,
                        timeout=self.timeout,
                    )

                self.waited = True
                if not notified:
                    notified = True
                    if self._on_wait is not None:
                        self._on_wait(
                            f"Waiting for cache lock on {self.resource} ({self.lock_path})..."
                        )
                remaining = deadline - now
                time.sleep(min(self.poll_interval, remaining))
        except BaseException:
            with contextlib.suppress(OSError):
                os.close(fd)
            raise

    def release(self) -> None:
        fd = self._fd
        acquired = self._acquired
        self._fd = None
        self._acquired = False
        if fd is None:
            return
        try:
            if acquired:
                with contextlib.suppress(OSError):
                    self._unlock(fd)
        finally:
            with contextlib.suppress(OSError):
                os.close(fd)

    def __enter__(self) -> CacheLock:
        return self.acquire()

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        self.release()
