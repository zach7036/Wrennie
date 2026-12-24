"""Insights: plain findings from the station's own history, each saying how it was measured.

The methods are described in docs/INSIGHTS.md. Every topic divides by listening time, so an
outage never reads as a quiet spell, and every comparison is like for like.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from .bird import bird
from .context import Ctx
from .explore import GROUPS, MEASURES, Query, explore, to_csv
from .front import TOPICS, front

__all__ = [
    "GROUPS",
    "MEASURES",
    "TOPICS",
    "Ctx",
    "InsightsCache",
    "Query",
    "bird",
    "explore",
    "front",
    "to_csv",
]


class InsightsCache:
    """Computed results, kept until the data changes or ``ttl_ms`` passes.

    ``version`` should change whenever new detections or reviews arrive; the time limit covers the
    slower drift of listening time and the calendar.
    """

    def __init__(self, ttl_ms: int = 600_000) -> None:
        self.ttl_ms = ttl_ms
        self._store: dict[Any, tuple[Any, int, Any]] = {}
        self._lock = threading.Lock()

    def get(self, key: Any, version: Any, now_ms: int, compute: Callable[[], Any]) -> Any:
        with self._lock:
            hit = self._store.get(key)
        if hit and hit[0] == version and now_ms - hit[1] < self.ttl_ms:
            return hit[2]
        value = compute()
        with self._lock:
            self._store[key] = (version, now_ms, value)
            if len(self._store) > 256:  # explore queries vary; keep the cache small
                oldest = sorted(self._store.items(), key=lambda kv: kv[1][1])[: len(self._store) - 200]
                for k, _ in oldest:
                    del self._store[k]
        return value

    def clear(self) -> None:
        """Forget everything worked out (the history itself changed: a station starting over)."""
        with self._lock:
            self._store.clear()
