"""Retry policy: which failures are transient and how long to wait."""

from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

TRANSIENT_EXCEPTIONS = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 4
    base_delay: float = 1.0
    max_delay: float = 30.0
    max_retry_after: float = 120.0

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")

    def is_transient_status(self, status: int) -> bool:
        return status == 429 or 500 <= status < 600

    def backoff(self, attempt: int, jitter: float) -> float:
        """Exponential delay after failed attempt `attempt` (1-based); `jitter` is in [0, 1)."""
        ceiling: float = min(self.max_delay, self.base_delay * 2.0 ** (attempt - 1))
        return ceiling / 2 + ceiling / 2 * jitter

    def retry_after(self, header: str | None, now: datetime) -> float | None:
        """Read `Retry-After` as delta-seconds or HTTP date, capped; None if unusable."""
        if header is None:
            return None
        value = header.strip()
        if value.isascii() and value.isdigit():
            seconds = float(value)
        else:
            try:
                when = parsedate_to_datetime(value)
            except (TypeError, ValueError):
                return None
            if when.tzinfo is None:
                when = when.replace(tzinfo=UTC)
            seconds = (when - now).total_seconds()
        return min(max(seconds, 0.0), self.max_retry_after)
