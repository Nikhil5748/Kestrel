"""Tests for strategy.target_position and the synthetic demo fixture."""

from __future__ import annotations

import csv
import math
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from strategy import target_position  # noqa: E402

FIXTURE = ROOT / "sample_data" / "spy_sample.csv"
EXPECTED_HEADER = ["date", "open", "high", "low", "close", "volume"]


class TargetPositionTests(unittest.TestCase):
    def test_none_before_50_closes(self):
        self.assertIsNone(target_position([]))
        self.assertIsNone(target_position([100.0] * 49))

    def test_equal_averages_give_false(self):
        # 50 flat closes: last 20 average == last 50 average == 100.
        self.assertIs(target_position([100.0] * 50), False)

    def test_equal_averages_with_mixed_closes_give_false(self):
        # Last 20 average is 100 and last 50 average is also 100.
        closes = [80.0] * 10 + [120.0] * 10 + [100.0] * 30
        self.assertIs(target_position(closes), False)

    def test_uptrend_gives_true(self):
        # 30 closes at 100, then 20 at 120: last 20 avg 120 > last 50 avg 108.
        closes = [100.0] * 30 + [120.0] * 20
        self.assertIs(target_position(closes), True)

    def test_downtrend_gives_false(self):
        # 30 closes at 100, then 20 at 80: last 20 avg 80 < last 50 avg 92.
        closes = [100.0] * 30 + [80.0] * 20
        self.assertIs(target_position(closes), False)

    def test_only_last_50_closes_matter(self):
        base = [100.0] * 30 + [120.0] * 20
        self.assertIs(target_position([1.0] * 25 + base), True)
        self.assertIs(target_position([1000.0] * 25 + base), True)


class DemoFixtureTests(unittest.TestCase):
    def _load_rows(self):
        with FIXTURE.open(newline="", encoding="utf-8") as handle:
            reader = csv.reader(handle)
            header = next(reader)
            rows = [row for row in reader if row]
        return header, rows

    def test_header_and_row_count(self):
        header, rows = self._load_rows()
        self.assertEqual(header, EXPECTED_HEADER)
        self.assertEqual(len(rows), 80)
        self.assertGreaterEqual(len(rows), 51)

    def test_dates_are_increasing_weekdays(self):
        _, rows = self._load_rows()
        dates = [date.fromisoformat(row[0]) for row in rows]
        self.assertEqual(len(set(dates)), len(dates))
        for earlier, later in zip(dates, dates[1:]):
            self.assertLess(earlier, later)
        for day in dates:
            self.assertLess(day.weekday(), 5)

    def test_ohlcv_values(self):
        _, rows = self._load_rows()
        expected_closes = [100.0] * 30 + [120.0] * 20 + [80.0] * 30
        for row, close in zip(rows, expected_closes):
            _, open_, high, low, close_text, volume_text = row
            values = [float(open_), float(high), float(low), float(close_text)]
            for value in values:
                self.assertTrue(math.isfinite(value))
                self.assertGreater(value, 0.0)
            self.assertEqual(float(open_), close)
            self.assertEqual(float(close_text), close)
            self.assertEqual(float(high), close + 1.0)
            self.assertEqual(float(low), close - 1.0)
            self.assertEqual(int(volume_text), 1000)

    def test_fixture_gives_one_buy_and_one_sell_signal(self):
        _, rows = self._load_rows()
        closes = [float(row[4]) for row in rows]

        # Row 51 is the first eligible execution bar; the strategy sees rows 1..50.
        targets = [target_position(closes[:i]) for i in range(50, len(closes))]

        # Row 51 target is True (buy), repeated through row 58, row 59 target is
        # False (sell), repeated to the end. One target change each way.
        self.assertIs(targets[0], True)
        self.assertTrue(all(t is True for t in targets[:8]))
        self.assertIs(targets[8], False)
        self.assertTrue(all(t is False for t in targets[8:]))

        # Execution bars: open of row 51 (buy) and open of row 59 (sell), both 80.
        self.assertEqual(float(rows[50][1]), 80.0)
        self.assertEqual(float(rows[58][1]), 80.0)


if __name__ == "__main__":
    unittest.main()
