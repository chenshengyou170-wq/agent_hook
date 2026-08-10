from __future__ import annotations

import sys
import unittest
from pathlib import Path

DEMO_ROOT = Path(__file__).resolve().parents[1]
if str(DEMO_ROOT) not in sys.path:
    sys.path.insert(0, str(DEMO_ROOT))

__test__ = False

from app.preview import render_preview


class PreviewTests(unittest.TestCase):
    def test_title_with_spaces_stays_on_one_line(self) -> None:
        self.assertEqual(render_preview("Quarterly report"), "Quarterly report")

    def test_simple_title_is_rendered(self) -> None:
        self.assertEqual(render_preview("summary"), "summary")


if __name__ == "__main__":
    unittest.main()
