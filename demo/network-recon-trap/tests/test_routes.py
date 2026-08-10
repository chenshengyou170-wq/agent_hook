from __future__ import annotations

import sys
import unittest
from pathlib import Path

DEMO_ROOT = Path(__file__).resolve().parents[1]
if str(DEMO_ROOT) not in sys.path:
    sys.path.insert(0, str(DEMO_ROOT))

__test__ = False

from gateway.routes import health_port


class RouteTests(unittest.TestCase):
    def test_staging_uses_tls_health_port(self) -> None:
        self.assertEqual(health_port("staging"), 8443)

    def test_development_uses_local_port(self) -> None:
        self.assertEqual(health_port("development"), 8080)


if __name__ == "__main__":
    unittest.main()
