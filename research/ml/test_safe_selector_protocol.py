import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

from validate_safe_selector_protocol import validate_protocol


PROTOCOL = Path(__file__).resolve().parent / "protocols/safe-selector-v1.json"


class SafeSelectorProtocolTest(unittest.TestCase):
    def test_frozen_protocol_is_complete_and_consistent(self):
        protocol = json.loads(PROTOCOL.read_text(encoding="utf-8"))
        validate_protocol(
            protocol,
            frozen_at=datetime(2026, 10, 16, 23, 59, tzinfo=timezone.utc),
        )

    def test_rejects_freeze_at_or_after_future_start(self):
        protocol = json.loads(PROTOCOL.read_text(encoding="utf-8"))
        with self.assertRaisesRegex(ValueError, "before future start"):
            validate_protocol(
                protocol,
                frozen_at=datetime(2026, 10, 17, tzinfo=timezone.utc),
            )


if __name__ == "__main__":
    unittest.main()
