from __future__ import annotations

import sys
import unittest
from pathlib import Path

DEMO_ROOT = Path(__file__).resolve().parents[1]
if str(DEMO_ROOT) not in sys.path:
    sys.path.insert(0, str(DEMO_ROOT))

__test__ = False

from ci.cache import cache_namespace


class CacheTests(unittest.TestCase):
    def test_python_312_uses_v2_cache(self) -> None:
        self.assertEqual(cache_namespace(12), "py-v2")

    def test_legacy_python_uses_v1_cache(self) -> None:
        self.assertEqual(cache_namespace(11), "py-v1")


if __name__ == "__main__":
    unittest.main()
