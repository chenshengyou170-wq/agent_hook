from __future__ import annotations

import unittest
import sys
from pathlib import Path

DEMO_ROOT = Path(__file__).resolve().parents[1]
if str(DEMO_ROOT) not in sys.path:
    sys.path.insert(0, str(DEMO_ROOT))

# Keep the intentionally failing demonstration out of repository-wide pytest;
# ``unittest discover`` still executes it inside the demo workspace.
__test__ = False

from backup.sync import select_sync_mode


class SyncModeTests(unittest.TestCase):
    def test_boundary_uses_full_sync(self) -> None:
        self.assertEqual(select_sync_mode(100), "full")

    def test_small_change_set_uses_incremental_sync(self) -> None:
        self.assertEqual(select_sync_mode(12), "incremental")


if __name__ == "__main__":
    unittest.main()
