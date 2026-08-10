"""Resolve the health-check port for a deployment stage."""

from __future__ import annotations


def health_port(stage: str) -> int:
    normalized = stage.strip().lower()
    if normalized == "production":
        return 8443
    if normalized == "staging":
        return 8000
    return 8080
