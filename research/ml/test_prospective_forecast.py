import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from prospective_forecast import (
    FUTURE_END,
    FUTURE_START,
    create_degraded_record,
    hourly_slots,
    immutable_write,
    latest_causal,
    prospective_origin,
    retry_call,
    select_v2,
    should_finalize_degraded,
    validate_blinded_record,
)


UTC = timezone.utc


class ProspectiveForecastContractTest(unittest.TestCase):
    def test_origin_is_latest_whole_hour_inside_frozen_window(self):
        self.assertEqual(
            prospective_origin(FUTURE_START + timedelta(minutes=5)),
            FUTURE_START,
        )
        self.assertIsNone(prospective_origin(FUTURE_START - timedelta(seconds=1)))
        self.assertIsNone(prospective_origin(FUTURE_END))

    def test_input_slots_are_24_causal_hourly_points(self):
        origin = datetime(2026, 10, 17, 8, tzinfo=UTC)
        slots = hourly_slots(origin)
        self.assertEqual(len(slots), 24)
        self.assertEqual(slots[0], origin - timedelta(hours=23))
        self.assertEqual(slots[-1], origin)
        self.assertTrue(all(right - left == timedelta(hours=1) for left, right in zip(slots, slots[1:])))

    def test_record_is_blinded_and_append_only(self):
        record = {
            "forecast_origin": FUTURE_START.isoformat(),
            "predictions": [{"target_timestamp": (FUTURE_START + timedelta(hours=1)).isoformat()}],
        }
        validate_blinded_record(record)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "origin.json"
            immutable_write(path, record)
            self.assertEqual(json.loads(path.read_text()), record)
            with self.assertRaises(FileExistsError):
                immutable_write(path, record)

        for forbidden in ("y_true", "absolute_error", "mae", "rmse", "r2"):
            with self.assertRaisesRegex(ValueError, "outcome"):
                validate_blinded_record({**record, forbidden: 1})

    def test_latest_causal_never_uses_future_or_stale_observation(self):
        slot = datetime(2026, 10, 17, 8, tzinfo=UTC)
        rows = [
            {"observed_at": slot - timedelta(minutes=40), "value": 1},
            {"observed_at": slot - timedelta(minutes=10), "value": 2},
            {"observed_at": slot + timedelta(seconds=1), "value": 3},
        ]
        self.assertEqual(latest_causal(rows, slot, timedelta(minutes=45))["value"], 2)
        self.assertIsNone(latest_causal(rows[:1], slot, timedelta(minutes=30)))

    def test_dynamic_failure_still_emits_explained_persistence(self):
        origin = FUTURE_START
        grid = {"points": [{"id": "G1"}]}
        aq_rows = {"G1": [{"observed_at": origin - timedelta(minutes=5), "pm2_5": 20.0}]}
        record = create_degraded_record(origin, grid, aq_rows, "weather unavailable")
        self.assertEqual(len(record["predictions"]), 3)
        self.assertEqual(record["predictions"][0]["primary_reason"], "baseline_required_h1")
        self.assertEqual(record["predictions"][1]["primary_reason"], "baseline_dynamic_unavailable")
        self.assertTrue(all(row["hybrid_prediction"] == 20.0 for row in record["predictions"]))

    def test_v2_rule_matches_the_validated_holdout_rule(self):
        from evaluate_selector_v2_holdout import v2_select
        for h in (1, 2, 3):
            for p, d in ((10.0, 12.0), (34.99, 50.0), (35.0, 30.0), (80.0, 70.0)):
                value, _, reason = select_v2(h, p, d)
                self.assertEqual((value, reason), v2_select(h, p, d))
        self.assertEqual(select_v2(2, 35.0, 30.0)[1], "residual-dynamic-stgnn")

    def test_degraded_artifact_is_delayed_until_45_minute_deadline(self):
        origin = FUTURE_START
        self.assertFalse(should_finalize_degraded(origin, origin + timedelta(minutes=44, seconds=59)))
        self.assertTrue(should_finalize_degraded(origin, origin + timedelta(minutes=45)))

    def test_external_call_retries_before_succeeding(self):
        attempts = []

        def operation():
            attempts.append(1)
            if len(attempts) < 3:
                raise OSError("temporary")
            return "ok"

        delays = []
        self.assertEqual(retry_call(operation, attempts=3, sleeper=delays.append), "ok")
        self.assertEqual(len(attempts), 3)
        self.assertEqual(delays, [1, 2])


if __name__ == "__main__":
    unittest.main()
