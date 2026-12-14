"""Browser-side reactive async data fetching and TTL query caching."""

from __future__ import annotations

import inspect
import time
from collections.abc import Callable
from typing import Any, Generic, TypeVar

from .reactive import State, batch, state

T = TypeVar("T")

_QUERY_CACHE: dict[str, tuple[float, Any]] = {}


class QueryResource(Generic[T]):
    """Reactive async resource with loading/error/data states and TTL caching."""

    def __init__(
        self,
        key: str,
        fetcher: Callable[[], Any],
        *,
        ttl_seconds: float = 60.0,
        auto_fetch: bool = True,
    ) -> None:
        self.key = key
        self._fetcher = fetcher
        self.ttl_seconds = ttl_seconds
        self.data: State[T | None] = state(None, name=f"query_data:{key}")
        self.loading: State[bool] = state(False, name=f"query_loading:{key}")
        self.error: State[str] = state("", name=f"query_err:{key}")
        self.from_cache: State[bool] = state(False, name=f"query_cached:{key}")

        cached = _QUERY_CACHE.get(key)
        if cached is not None and (time.monotonic() - cached[0]) <= ttl_seconds:
            self.data.set(cached[1])
            self.from_cache.set(True)
        elif auto_fetch:
            self._schedule_fetch()

    def _schedule_fetch(self) -> None:
        try:
            import asyncio

            asyncio.get_running_loop()
            asyncio.ensure_future(self.refetch())
        except RuntimeError:
            # Outside an active event loop (e.g. synchronous unit test), caller awaits refetch()
            pass

    async def refetch(self, *, bypass_cache: bool = False) -> T | None:
        if not bypass_cache:
            cached = _QUERY_CACHE.get(self.key)
            if cached is not None and (time.monotonic() - cached[0]) <= self.ttl_seconds:
                with batch():
                    self.data.set(cached[1])
                    self.from_cache.set(True)
                    self.error.set("")
                return cached[1]

        with batch():
            self.loading.set(True)
            self.error.set("")
            self.from_cache.set(False)
        try:
            res = self._fetcher()
            if inspect.isawaitable(res):
                res = await res
            _QUERY_CACHE[self.key] = (time.monotonic(), res)
            self.data.set(res)
            return res
        except Exception as exc:  # noqa: BLE001
            self.error.set(str(exc))
            return None
        finally:
            self.loading.set(False)


def use_query(
    key: str,
    fetcher: Callable[[], Any],
    *,
    ttl_seconds: float = 60.0,
    auto_fetch: bool = True,
) -> QueryResource[Any]:
    """Create or read a cached reactive query resource in browser Python."""
    return QueryResource(key, fetcher, ttl_seconds=ttl_seconds, auto_fetch=auto_fetch)


def invalidate_query(key: str) -> None:
    """Remove a cached query entry so the next fetch pulls fresh data."""
    _QUERY_CACHE.pop(key, None)


def clear_query_cache() -> None:
    """Clear all cached browser query entries."""
    _QUERY_CACHE.clear()
