"""Tests for the shared JSON contract, validation, and write helper."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import contract  # noqa: E402


def active_snapshot():
    return contract.snapshot(
        mode=contract.MODE_HISTORICAL,
        status=contract.STATUS_ACTIVE,
        strategy_version="v1",
        start_date="2024-01-02",
        updated_at="2024-01-05T21:00:00Z",
        strategy_return_pct=1.23456,
        benchmark_return_pct=2.5,
        max_drawdown_pct=3.1,
        equity=[contract.equity_record("2024-01-02", 10000, 10000)],
        trades=[contract.trade_record("2024-01-02", "BUY", 10, 100)],
    )


class SnapshotTests(unittest.TestCase):
    def test_active_snapshot_shape_and_rounding(self):
        data = active_snapshot()
        self.assertEqual(set(data.keys()), set(contract.REQUIRED_KEYS))
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["strategy_return_pct"], 1.2346)
        self.assertEqual(data["benchmark_return_pct"], 2.5)
        self.assertEqual(data["max_drawdown_pct"], 3.1)
        self.assertEqual(data["trade_count"], 1)
        self.assertEqual(
            data["trades"],
            [{"date": "2024-01-02", "side": "buy", "shares": 10, "fill_price": 100.0}],
        )
        contract.validate_snapshot(data)

    def test_crypto_paper_mode_is_accepted(self):
        contract.validate_snapshot(contract.pending_snapshot(contract.MODE_CRYPTO, "btc1"))

    def test_pending_snapshot_has_null_metrics_and_empty_series(self):
        data = contract.pending_snapshot(contract.MODE_FORWARD, "v1")
        self.assertEqual(data["status"], "pending")
        self.assertIsNone(data["start_date"])
        self.assertIsNone(data["strategy_return_pct"])
        self.assertIsNone(data["benchmark_return_pct"])
        self.assertIsNone(data["max_drawdown_pct"])
        self.assertEqual(data["trade_count"], 0)
        self.assertEqual(data["equity"], [])
        self.assertEqual(data["trades"], [])
        self.assertRegex(data["updated_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        contract.validate_snapshot(data)

    def test_equity_record_accepts_date_objects(self):
        record = contract.equity_record(date(2024, 1, 2), Decimal("10000.005"), Decimal("9999.994"))
        self.assertEqual(
            record,
            {"date": "2024-01-02", "strategy_equity": 10000.0, "benchmark_equity": 9999.99},
        )


class DrawdownTests(unittest.TestCase):
    def test_largest_decline_from_any_prior_peak(self):
        self.assertEqual(float(contract.max_drawdown_pct([100, 120, 90, 130, 65])), 50.0)

    def test_recovery_keeps_the_worst_prior_drawdown(self):
        self.assertEqual(float(contract.max_drawdown_pct([100, 80, 120, 110])), 20.0)

    def test_flat_or_single_series_has_zero_drawdown(self):
        self.assertEqual(contract.max_drawdown_pct([]), 0)
        self.assertEqual(contract.max_drawdown_pct([100]), 0)
        self.assertEqual(contract.max_drawdown_pct([100, 100, 100]), 0)


class ValidationTests(unittest.TestCase):
    def assertInvalid(self, data, pattern):
        with self.assertRaisesRegex(ValueError, pattern):
            contract.validate_snapshot(data)

    def test_missing_and_extra_keys(self):
        data = active_snapshot()
        del data["equity"]
        self.assertInvalid(data, "missing required keys: equity")
        data = active_snapshot()
        data["note"] = "extra"
        self.assertInvalid(data, "unknown keys: note")

    def test_versions_modes_and_status(self):
        data = active_snapshot()
        data["schema_version"] = 2
        self.assertInvalid(data, "schema_version")
        data = active_snapshot()
        data["mode"] = "other"
        self.assertInvalid(data, "mode must be")
        data = active_snapshot()
        data["status"] = "other"
        self.assertInvalid(data, "status must be")
        data = active_snapshot()
        data["strategy_version"] = " "
        self.assertInvalid(data, "strategy_version")

    def test_pending_rules(self):
        data = contract.pending_snapshot(contract.MODE_FORWARD, "v1")
        data["strategy_return_pct"] = 1.0
        self.assertInvalid(data, "pending snapshot must have null")
        data = contract.pending_snapshot(contract.MODE_FORWARD, "v1")
        data["equity"] = [contract.equity_record("2024-01-02", 1, 1)]
        self.assertInvalid(data, "pending snapshot must have empty")
        data = contract.pending_snapshot(contract.MODE_FORWARD, "v1")
        data["trades"] = [contract.trade_record("2024-01-02", "buy", 1, 100)]
        data["trade_count"] = 1
        self.assertInvalid(data, "empty series")

    def test_active_requires_start_date_and_metrics(self):
        data = active_snapshot()
        data["start_date"] = None
        self.assertInvalid(data, "active snapshot must have a start_date")
        data = active_snapshot()
        data["max_drawdown_pct"] = None
        self.assertInvalid(data, "active snapshot must have max_drawdown_pct")

    def test_series_rules(self):
        data = active_snapshot()
        data["trade_count"] = 2
        self.assertInvalid(data, "trade_count must equal")
        data = active_snapshot()
        data["equity"] = [
            contract.equity_record("2024-01-03", 1, 1),
            contract.equity_record("2024-01-02", 1, 1),
        ]
        self.assertInvalid(data, "strictly increasing")
        data = active_snapshot()
        data["trades"][0]["side"] = "BUY"
        self.assertInvalid(data, "side must be buy or sell")
        data = active_snapshot()
        data["max_drawdown_pct"] = -1
        self.assertInvalid(data, "nonnegative")
        data = active_snapshot()
        data["updated_at"] = "2024-01-05 21:00:00"
        self.assertInvalid(data, "updated_at")


class WriteSnapshotTests(unittest.TestCase):
    def test_writes_valid_json_and_creates_parents(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "nested" / "snap.json"
        data = active_snapshot()
        contract.write_snapshot(path, data)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), data)
        self.assertEqual(list(path.parent.glob("*.tmp")), [])

    def test_invalid_snapshot_is_not_written(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "snap.json"
        data = active_snapshot()
        data["mode"] = "bad"
        with self.assertRaises(ValueError):
            contract.write_snapshot(path, data)
        self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
