"""In-process request counters for the public (buyer and supplier) pages.

Kept in memory for the last hour, per API process. Good enough to notice a
broken bid portal; a multi-process deployment should export these to a
metrics system instead.
"""

from __future__ import annotations

import time
from collections import deque

WINDOW_SECONDS = 3600
PUBLIC_PREFIX = "/v1/public/"
_events: deque[tuple[float, bool]] = deque(maxlen=50_000)


def record(path: str, status_code: int) -> None:
    if path.startswith(PUBLIC_PREFIX):
        _events.append((time.time(), status_code >= 500))


def public_error_rate() -> tuple[int, float]:
    """(requests in the last hour, share that were server errors)."""
    cutoff = time.time() - WINDOW_SECONDS
    recent = [failed for at, failed in _events if at >= cutoff]
    return len(recent), (sum(recent) / len(recent) if recent else 0.0)


def reset() -> None:
    _events.clear()
