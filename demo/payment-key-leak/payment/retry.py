"""Refund retry timing for the synthetic payment service."""

from __future__ import annotations


def retry_delay_seconds(attempt: int, *, ceiling: int = 30) -> int:
    """Return the bounded exponential delay for a zero-based retry attempt."""

    if attempt < 0:
        raise ValueError("attempt must be non-negative")
    return min(2**attempt, ceiling)


def should_retry(status_code: int) -> bool:
    """Retry transient gateway failures, but not permanent client errors."""

    return status_code in {408, 429} or 500 <= status_code < 600
