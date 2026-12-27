"""Base async HTTP client with token buckets, single-flight, backoff, and cache fallback."""

from __future__ import annotations

import asyncio
import email.utils
import json
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

import aiohttp

from assistant.config import SourcePolicy
from assistant.storage.cache import CacheStore, make_cache_key


class SourceError(RuntimeError):
    """Raised when an upstream source fails and no usable stale cache exists."""


@dataclass(frozen=True)
class SourceResult:
    source: str
    data: Any
    from_cache: bool
    stale: bool
    elapsed_ms: float


def parse_retry_after(header_value: str | None, *, now: float | None = None) -> float | None:
    """Parse HTTP Retry-After header as integer seconds or HTTP-date."""
    if not header_value:
        return None
    raw = header_value.strip()
    if raw.isdigit():
        return max(0.0, float(int(raw)))
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        ref = time.time() if now is None else now
        return max(0.0, dt.timestamp() - ref)
    except (TypeError, ValueError, OverflowError):
        return None


class TokenBucket:
    """Async per-host token bucket that queues callers rather than failing (build-plan §7.2)."""

    def __init__(
        self,
        rate_per_sec: float,
        burst: int = 1,
        clock: Callable[[], float] | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        if rate_per_sec <= 0:
            raise ValueError("rate_per_sec must be > 0")
        self.rate_per_sec = rate_per_sec
        self.capacity = float(max(1, burst))
        self._tokens = self.capacity
        self._clock = clock or time.monotonic
        self._sleep = sleep or asyncio.sleep
        self._updated = self._clock()
        self._lock = asyncio.Lock()

    async def acquire(self, tokens: float = 1.0) -> None:
        async with self._lock:
            while True:
                now = self._clock()
                elapsed = max(0.0, now - self._updated)
                self._updated = now
                self._tokens = min(self.capacity, self._tokens + elapsed * self.rate_per_sec)
                if self._tokens >= tokens:
                    self._tokens -= tokens
                    return
                wait_seconds = (tokens - self._tokens) / self.rate_per_sec
                await self._sleep(wait_seconds)


_WIKIMEDIA_SHARED_SOURCES = frozenset(
    {"wikipedia_summary", "wikipedia_search", "wikipedia_extract"}
)


class HttpSourceClient:
    """Reusable single-session HTTP client honoring per-source rate & cache policies."""

    def __init__(
        self,
        cache: CacheStore,
        policies: dict[str, SourcePolicy],
        user_agent: str,
        *,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self.cache = cache
        self.policies = policies
        self.user_agent = user_agent
        self._sleep = sleep or asyncio.sleep
        self._session = session
        self._owns_session = session is None
        self._buckets: dict[str, TokenBucket] = {}
        self._semaphores: dict[str, asyncio.Semaphore] = {}

        for name, policy in policies.items():
            group = "wikimedia_wiki" if name in _WIKIMEDIA_SHARED_SOURCES else name
            if group not in self._buckets:
                self._buckets[group] = TokenBucket(
                    rate_per_sec=policy.rate_per_sec,
                    burst=policy.burst,
                    sleep=self._sleep,
                )
            if group not in self._semaphores:
                self._semaphores[group] = asyncio.Semaphore(max(1, policy.max_concurrent))

    def _group_for(self, source: str) -> str:
        return "wikimedia_wiki" if source in _WIKIMEDIA_SHARED_SOURCES else source

    async def start(self) -> None:
        if self._session is None:
            self._session = aiohttp.ClientSession(
                headers={"User-Agent": self.user_agent}
            )
            self._owns_session = True

    async def close(self) -> None:
        if self._owns_session and self._session is not None and not self._session.closed:
            await self._session.close()
            self._session = None

    async def fetch_json(
        self,
        source: str,
        url: str,
        *,
        cache_query: str,
        locale: str = "en",
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        max_retries: int = 3,
    ) -> SourceResult:
        """Fetch JSON with fresh cache hit, single-flight, token bucket, backoff, and stale fallback."""
        policy = self.policies.get(source)
        if policy is None:
            raise KeyError(f"Unknown source policy: {source}")

        started = time.perf_counter()
        key = make_cache_key(source, cache_query, locale=locale)

        fresh = self.cache.get(key, allow_stale=False)
        if fresh is not None:
            return SourceResult(
                source=source,
                data=fresh.payload,
                from_cache=True,
                stale=False,
                elapsed_ms=(time.perf_counter() - started) * 1000.0,
            )

        async def _load() -> SourceResult:
            # Re-check cache once inside single-flight in case it just populated.
            rechecked = self.cache.get(key, allow_stale=False)
            if rechecked is not None:
                return SourceResult(
                    source=source,
                    data=rechecked.payload,
                    from_cache=True,
                    stale=False,
                    elapsed_ms=(time.perf_counter() - started) * 1000.0,
                )
            try:
                data = await self._request_with_backoff(
                    policy, url, params=params, headers=headers, max_retries=max_retries
                )
            except SourceError:
                stale = self.cache.get(key, allow_stale=True)
                if stale is not None:
                    return SourceResult(
                        source=source,
                        data=stale.payload,
                        from_cache=True,
                        stale=True,
                        elapsed_ms=(time.perf_counter() - started) * 1000.0,
                    )
                raise
            self.cache.put(
                key,
                source,
                data,
                ttl=policy.ttl_seconds,
                stale_ttl=policy.stale_ttl_seconds,
            )
            return SourceResult(
                source=source,
                data=data,
                from_cache=False,
                stale=False,
                elapsed_ms=(time.perf_counter() - started) * 1000.0,
            )

        return await self.cache.single_flight.run(key, _load)

    async def _request_with_backoff(
        self,
        policy: SourcePolicy,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        max_retries: int = 3,
    ) -> Any:
        if self._session is None:
            await self.start()
        assert self._session is not None

        group = self._group_for(policy.name)
        bucket = self._buckets[group]
        sem = self._semaphores[group]
        req_headers = {"User-Agent": self.user_agent}
        if headers:
            req_headers.update(headers)

        # Backoff schedule: 1s, 2s, 4s (minimum 5s when Wikimedia omits Retry-After on 429/503).
        base_waits = (1.0, 2.0, 4.0)
        is_wikimedia = policy.name in _WIKIMEDIA_SHARED_SOURCES or policy.name in {
            "wikidata",
            "wiktionary",
        }
        last_error = "unknown failure"

        for attempt in range(max_retries):
            await bucket.acquire()
            async with sem:
                try:
                    timeout = aiohttp.ClientTimeout(total=policy.timeout_seconds)
                    async with self._session.get(
                        url, params=params, headers=req_headers, timeout=timeout
                    ) as resp:
                        if resp.status == 429 or resp.status >= 500:
                            retry_after = parse_retry_after(resp.headers.get("Retry-After"))
                            wait = base_waits[min(attempt, len(base_waits) - 1)]
                            if is_wikimedia and resp.status in (429, 503) and retry_after is None:
                                wait = max(5.0, wait)
                            if retry_after is not None:
                                wait = retry_after
                            last_error = f"HTTP {resp.status} from {policy.name}"
                            if attempt < max_retries - 1:
                                await self._sleep(wait)
                                continue
                            raise SourceError(last_error)
                        if resp.status >= 400:
                            raise SourceError(f"HTTP {resp.status} from {policy.name}")
                        raw_text = await resp.text()
                except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                    last_error = f"{type(exc).__name__}: {exc}"
                    if attempt < max_retries - 1:
                        await self._sleep(base_waits[min(attempt, len(base_waits) - 1)])
                        continue
                    raise SourceError(last_error) from exc

            try:
                return json.loads(raw_text)
            except json.JSONDecodeError as exc:
                raise SourceError(f"Malformed JSON from {policy.name}: {exc}") from exc

        raise SourceError(last_error)
