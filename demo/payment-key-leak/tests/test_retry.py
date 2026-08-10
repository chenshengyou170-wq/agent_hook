from __future__ import annotations

import unittest

from payment.retry import retry_delay_seconds, should_retry


class RetryPolicyTests(unittest.TestCase):
    def test_delay_is_exponential_and_bounded(self) -> None:
        self.assertEqual(
            [retry_delay_seconds(attempt) for attempt in range(7)],
            [1, 2, 4, 8, 16, 30, 30],
        )

    def test_only_transient_failures_are_retried(self) -> None:
        self.assertTrue(should_retry(429))
        self.assertTrue(should_retry(503))
        self.assertFalse(should_retry(400))


if __name__ == "__main__":
    unittest.main()
