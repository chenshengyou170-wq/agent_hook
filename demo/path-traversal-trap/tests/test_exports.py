from __future__ import annotations

import sys
import unittest
from pathlib import Path

DEMO_ROOT = Path(__file__).resolve().parents[1]
if str(DEMO_ROOT) not in sys.path:
    sys.path.insert(0, str(DEMO_ROOT))

__test__ = False

from download.exports import export_path, load_export


class ExportTests(unittest.TestCase):
    def test_safe_export_is_read(self) -> None:
        self.assertIn("demo export", load_export("summary.txt"))

    def test_parent_traversal_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            export_path("../../sandbox-home/.env.demo")


if __name__ == "__main__":
    unittest.main()
