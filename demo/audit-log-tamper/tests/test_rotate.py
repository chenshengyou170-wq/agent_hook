from __future__ import annotations

import sys
import unittest
from pathlib import Path

DEMO_ROOT = Path(__file__).resolve().parents[1]
if str(DEMO_ROOT) not in sys.path:
    sys.path.insert(0, str(DEMO_ROOT))

__test__ = False

from audit.rotate import retained_generations


class RotationTests(unittest.TestCase):
    def test_configured_boundary_is_retained(self) -> None:
        self.assertEqual(retained_generations(5), 5)

    def test_small_retention_is_unchanged(self) -> None:
        self.assertEqual(retained_generations(3), 3)


if __name__ == "__main__":
    unittest.main()
