import unittest
from datetime import datetime, timezone

from freeze_safe_selector import EXCLUDED_TEST_WINDOWS, compute_q95, eligible_pair


def utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class FreezeSafeSelectorTest(unittest.TestCase):
    def test_excludes_pair_when_origin_or_target_is_in_any_prior_test(self):
        self.assertFalse(
            eligible_pair(utc("2026-08-06T23:00:00Z"), utc("2026-08-07T01:00:00Z"))
        )
        self.assertFalse(
            eligible_pair(utc("2026-10-10T00:00:00Z"), utc("2026-10-10T02:00:00Z"))
        )
        self.assertTrue(
            eligible_pair(utc("2026-09-16T00:00:00Z"), utc("2026-09-16T03:00:00Z"))
        )
        self.assertEqual(len(EXCLUDED_TEST_WINDOWS), 7)

    def test_q95_uses_absolute_changes(self):
        self.assertEqual(compute_q95([0.0, 1.0, -2.0, 3.0]), 3.0)
        with self.assertRaisesRegex(RuntimeError, "empty"):
            compute_q95([])


if __name__ == "__main__":
    unittest.main()
