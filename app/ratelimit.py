"""A small in-memory limit on questions per client per minute.

The deployed agent is reachable by anyone with its URL and every question costs model time
(or money, with a hosted model). One process, one container: memory is enough.
"""

import threading
import time
from collections import defaultdict, deque

WINDOW_SECONDS = 60.0
MAX_CLIENTS = 1000


class RateLimiter:
    def __init__(self, per_minute: int):
        self.per_minute = per_minute  # 0 switches the limit off
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, client: str) -> float:
        """0 when the request may go ahead, else the seconds to wait."""
        if self.per_minute <= 0:
            return 0.0
        now = time.monotonic()
        with self._lock:
            hits = self._hits[client]
            while hits and now - hits[0] >= WINDOW_SECONDS:
                hits.popleft()
            if len(hits) >= self.per_minute:
                return max(1.0, WINDOW_SECONDS - (now - hits[0]))
            hits.append(now)
            if len(self._hits) > MAX_CLIENTS:  # forget clients with no recent requests
                for key in [k for k, v in self._hits.items() if not v or now - v[-1] >= WINDOW_SECONDS]:
                    del self._hits[key]
            return 0.0
