"""Disk cache for raw API responses so development runs stop hammering the APIs."""

from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any

log = logging.getLogger("atspoll.cache")


class ResponseCache:
    def __init__(self, directory: Path, ttl_seconds: int, enabled: bool = True) -> None:
        self.directory = Path(directory)
        self.ttl = ttl_seconds
        self.enabled = enabled and ttl_seconds > 0

    def _path(self, url: str) -> Path:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]
        return self.directory / f"{digest}.json"

    def get(self, url: str) -> Any | None:
        if not self.enabled:
            return None
        path = self._path(url)
        try:
            envelope = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            return None
        age = time.time() - envelope.get("fetched_at", 0)
        if age > self.ttl:
            return None
        log.debug("cache hit", extra={"url": url, "age_s": round(age)})
        return envelope.get("body")

    def set(self, url: str, body: Any) -> None:
        if not self.enabled:
            return
        path = self._path(url)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"url": url, "fetched_at": time.time(), "body": body}),
                encoding="utf-8",
            )
            tmp.replace(path)
        except OSError as exc:
            log.warning("cache write failed", extra={"url": url, "error": str(exc)})

    def clear(self) -> int:
        if not self.directory.exists():
            return 0
        count = 0
        for path in self.directory.glob("*.json"):
            try:
                path.unlink()
                count += 1
            except OSError:
                pass
        return count
