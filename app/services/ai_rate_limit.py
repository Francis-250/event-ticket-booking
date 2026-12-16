import math
from collections import deque
from threading import Lock
from time import monotonic

from app.core.config import settings
from app.core.errors import APIError


class SlidingWindowRateLimiter:
    """In-process per-key sliding window limiter for AI requests.

    A single API process keeps the counters in memory. Running several workers
    would need a shared store, which this project does not require yet.
    """

    def __init__(self, *, limit: int, window_seconds: float) -> None:
        if limit <= 0 or window_seconds <= 0:
            raise ValueError("limit and window_seconds must be positive")
        self.limit = limit
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = {}
        self._lock = Lock()

    def check(self, key: str) -> None:
        now = monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= self.limit:
                retry_after = max(1, math.ceil(hits[0] + self.window_seconds - now))
                raise APIError(
                    429,
                    "Too many AI requests. Please try again in a moment.",
                    code="rate_limited",
                    details={"retry_after_seconds": retry_after},
                    headers={"Retry-After": str(retry_after)},
                )
            hits.append(now)
            self._prune(cutoff)

    def _prune(self, cutoff: float) -> None:
        if len(self._hits) <= 1000:
            return
        self._hits = {key: hits for key, hits in self._hits.items() if hits and hits[-1] > cutoff}

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


ai_rate_limiter = SlidingWindowRateLimiter(
    limit=settings.ai_rate_limit_requests,
    window_seconds=settings.ai_rate_limit_window_seconds,
)
