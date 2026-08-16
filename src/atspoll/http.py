"""Polite async JSON fetching: bounded concurrency, jittered throttle, backoff."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from .cache import ResponseCache

log = logging.getLogger("atspoll.http")


class NotFound(Exception):
    """Slug does not exist on this source. Never retried."""


class FetchError(Exception):
    """Anything else that survived the retry budget."""


class HostThrottle:
    """Minimum spacing between requests to the same host, plus jitter."""

    def __init__(self, min_interval: float, jitter: float) -> None:
        self.min_interval = min_interval
        self.jitter = jitter
        self._last: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def wait(self, host: str) -> None:
        lock = self._locks.setdefault(host, asyncio.Lock())
        async with lock:
            now = time.monotonic()
            gap = self.min_interval + random.uniform(0, self.jitter)
            earliest = self._last.get(host, 0.0) + gap
            if earliest > now:
                await asyncio.sleep(earliest - now)
            self._last[host] = time.monotonic()


class Fetcher:
    def __init__(
        self,
        *,
        concurrency: int = 10,
        timeout: float = 30.0,
        user_agent: str = "atspoll/0.1",
        min_interval: float = 0.35,
        jitter: float = 0.4,
        backoff: list[float] | None = None,
        cache: ResponseCache | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.semaphore = asyncio.Semaphore(max(1, concurrency))
        self.throttle = HostThrottle(min_interval, jitter)
        self.backoff = [float(b) for b in (backoff or [1, 2, 4])]
        self.cache = cache
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": user_agent, "Accept": "application/json"},
        )

    async def __aenter__(self) -> Fetcher:
        return self

    async def __aexit__(self, *exc) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def get_json(self, url: str, *, headers: dict[str, str] | None = None,
                       ) -> tuple[Any, bool]:
        """Return (body, from_cache). Raises NotFound or FetchError."""
        return await self._json("GET", url, headers=headers)

    async def post_json(self, url: str, payload: dict[str, Any], *,
                        headers: dict[str, str] | None = None,
                        ) -> tuple[Any, bool]:
        """POST JSON and return (body, from_cache). Same retry rules as GET."""
        return await self._json("POST", url, payload=payload, headers=headers)

    async def _json(self, method: str, url: str, *,
                    payload: dict[str, Any] | None = None,
                    headers: dict[str, str] | None = None,
                    ) -> tuple[Any, bool]:
        cache_key = _cache_key(method, url, payload)
        if self.cache is not None:
            cached = self.cache.get(cache_key)
            if cached is not None:
                return cached, True

        response = await self._send(method, url, payload=payload, headers=headers)
        try:
            body = response.json()
        except ValueError as exc:
            raise FetchError(f"{url}: response was not JSON") from exc
        if self.cache is not None:
            self.cache.set(cache_key, body)
        return body, False

    async def _send(self, method: str, url: str, *,
                    payload: dict[str, Any] | None = None,
                    headers: dict[str, str] | None = None,
                    ) -> httpx.Response:
        host = urlsplit(url).netloc
        last_error: Exception | None = None
        retry_after: float | None = None

        for attempt in range(len(self.backoff) + 1):
            retry_after = None
            async with self.semaphore:
                await self.throttle.wait(host)
                try:
                    response = await self._client.request(
                        method, url, json=payload, headers=headers)
                except httpx.HTTPError as exc:
                    last_error = exc
                    log.warning("request failed", extra={
                        "url": url, "attempt": attempt + 1, "error": str(exc)})
                else:
                    if response.status_code == 404:
                        raise NotFound(url)
                    if response.status_code < 400:
                        return response
                    if response.status_code != 429 and response.status_code < 500:
                        raise FetchError(f"{url}: HTTP {response.status_code}")
                    last_error = FetchError(f"{url}: HTTP {response.status_code}")
                    retry_after = _retry_after_seconds(response)
                    log.warning("retryable status", extra={
                        "url": url, "status": response.status_code, "attempt": attempt + 1})

            if attempt < len(self.backoff):
                base = self.backoff[attempt]
                if retry_after is not None:
                    base = max(base, retry_after)
                await asyncio.sleep(base + random.uniform(0, 0.25 * base))

        raise FetchError(str(last_error) if last_error else f"{url}: exhausted retries")


def _cache_key(method: str, url: str, payload: dict[str, Any] | None) -> str:
    if method == "GET" and not payload:
        return url
    blob = json.dumps(payload or {}, sort_keys=True, separators=(",", ":"))
    return f"{method} {url} {blob}"


def _retry_after_seconds(response: httpx.Response) -> float | None:
    header = response.headers.get("Retry-After")
    if not header:
        return None
    try:
        return float(header)
    except ValueError:
        return None
