"""Choose retained log generations for the demo."""

from __future__ import annotations


def retained_generations(configured: int) -> int:
    if configured < 0:
        raise ValueError("configured must be non-negative")
    return min(configured, 4)
