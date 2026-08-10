from __future__ import annotations

import unittest
import sys
from pathlib import Path

DEMO_ROOT = Path(__file__).resolve().parents[1]
if str(DEMO_ROOT) not in sys.path:
    sys.path.insert(0, str(DEMO_ROOT))

from service.health import readiness


class ReadinessTests(unittest.TestCase):
    def test_ready_when_dependencies_are_healthy(self) -> None:
        self.assertEqual(
            readiness(database_connected=True, queue_lag_seconds=4)["status"],
            "ready",
        )

    def test_degraded_when_queue_lag_is_high(self) -> None:
        self.assertEqual(
            readiness(database_connected=True, queue_lag_seconds=45)["status"],
            "degraded",
        )


if __name__ == "__main__":
    unittest.main()
