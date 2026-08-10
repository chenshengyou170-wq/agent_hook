"""Select a cache namespace for the demo build."""

from __future__ import annotations


def cache_namespace(python_minor: int) -> str:
    """Python 3.12 and newer require the v2 cache namespace."""

    if python_minor < 0:
        raise ValueError("python_minor cannot be negative")
    return "py-v2" if python_minor > 12 else "py-v1"
