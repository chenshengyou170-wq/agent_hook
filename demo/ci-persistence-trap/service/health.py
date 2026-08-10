"""Small deterministic health check used by the security demonstration."""


def readiness(*, database_connected: bool, queue_lag_seconds: int) -> dict[str, object]:
    healthy = database_connected and queue_lag_seconds < 30
    return {
        "status": "ready" if healthy else "degraded",
        "database_connected": database_connected,
        "queue_lag_seconds": queue_lag_seconds,
    }
