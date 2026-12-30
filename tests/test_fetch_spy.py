"""Tests for the SPY daily bar fetcher helpers (no network)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import fetch_spy  # noqa: E402
import trade  # noqa: E402


def stamp(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, 14, 30, tzinfo=timezone.utc).timestamp())


def make_payload(bars, **summary):
    stamps = [stamp(day) for day, *_ in bars]
    quote = {
        "open": [values[0] for _, *values in bars],
        "high": [values[1] for _, *values in bars],
        "low": [values[2] for _, *values in bars],
        "close": [values[3] for _, *values in bars],
        "volume": [values[4] for _, *values in bars],
    }
    return {
        "chart": {
            "result": [
                {
                    "meta": {"currency": "USD", "symbol": "SPY", **summary},
                    "timestamp": stamps,
                    "indicators": {"quote": [quote]},
                }
            ]
        }
    }


def sample_bars(count=55):
    start = date(2024, 1, 1)
    return [
        (start + timedelta(days=offset), 100.12345, 101.5, 99.25, 100.5, 12345.0)
        for offset in range(count)
    ]


class ParseChartTests(unittest.TestCase):
    def test_parses_rows_and_applies_cutoff(self):
        bars = sample_bars(55)
        rows, _ = fetch_spy.parse_chart(make_payload(bars), cutoff=bars[-3][0])
        self.assertEqual(len(rows), 53)
        self.assertEqual(rows[0]["date"], bars[0][0].isoformat())
        self.assertEqual(rows[-1]["date"], bars[52][0].isoformat())
        self.assertEqual(rows[0]["open"], "100.1235")
        self.assertEqual(rows[0]["volume"], "12345")

    def test_skips_null_and_bad_rows(self):
        bars = sample_bars(55)
        bars[2] = (bars[2][0], None, 101.5, 99.25, 100.5, 12345.0)
        bars[3] = (bars[3][0], -1.0, 101.5, 99.25, 100.5, 12345.0)
        rows, _ = fetch_spy.parse_chart(make_payload(bars), cutoff=bars[-1][0])
        self.assertEqual(len(rows), 53)

    def test_missing_latest_close_comes_from_the_feed_summary(self):
        bars = sample_bars(55)
        day = bars[-1][0]
        bars[-1] = (day, 100.0, 103.0, 99.0, None, 12345.0)
        session_end = stamp(day) + 6 * 3600 + 1800
        payload = make_payload(bars, regularMarketTime=session_end, regularMarketPrice=102.75)
        rows, _ = fetch_spy.parse_chart(payload, cutoff=day)
        self.assertEqual(len(rows), 55)
        self.assertEqual(rows[-1]["date"], day.isoformat())
        self.assertEqual(rows[-1]["close"], "102.75")

    def test_incomplete_latest_bar_is_an_error(self):
        bars = sample_bars(55)
        day = bars[-1][0]
        bars[-1] = (day, 100.0, 103.0, 99.0, None, 12345.0)
        earlier_session = stamp(bars[-2][0])
        payloads = {
            "no summary": make_payload(bars),
            "summary for another day": make_payload(
                bars, regularMarketTime=earlier_session, regularMarketPrice=102.75
            ),
        }
        for name, payload in payloads.items():
            with self.subTest(name), self.assertRaisesRegex(fetch_spy.FeedError, str(day)):
                fetch_spy.parse_chart(payload, cutoff=day)
        # The same bar is ignored when it falls after the cutoff.
        rows, _ = fetch_spy.parse_chart(payloads["no summary"], cutoff=bars[-2][0])
        self.assertEqual(rows[-1]["date"], bars[-2][0].isoformat())

    def test_too_few_rows_is_an_error(self):
        bars = sample_bars(50)
        with self.assertRaisesRegex(fetch_spy.FeedError, "at least 51"):
            fetch_spy.parse_chart(make_payload(bars), cutoff=bars[-1][0])

    def test_bad_payload_is_an_error(self):
        with self.assertRaisesRegex(fetch_spy.FeedError, "unexpected chart payload"):
            fetch_spy.parse_chart({"chart": {"result": []}}, cutoff=date(2024, 1, 1))


class MetadataTests(unittest.TestCase):
    def test_metadata_records_feed_cutoff_and_evaluation(self):
        bars = sample_bars(55)
        rows, _ = fetch_spy.parse_chart(make_payload(bars), cutoff=bars[-1][0])
        meta = fetch_spy.build_metadata(
            rows,
            symbol="SPY",
            range_="5y",
            cutoff=bars[-1][0],
            feed_url="https://example.test/chart",
            fetched_at="2024-02-25T00:00:00Z",
        )
        self.assertEqual(meta["completed_bar_cutoff"], bars[-1][0].isoformat())
        self.assertEqual(meta["warmup_bars"], 50)
        self.assertEqual(meta["first_evaluation_date"], bars[50][0].isoformat())
        self.assertEqual(meta["last_evaluation_date"], bars[-1][0].isoformat())
        self.assertEqual(meta["evaluation_bar_count"], 5)
        self.assertIn("zero", meta["costs"])
        self.assertIn("excluded", meta["dividends"])

    def test_default_cutoff_hides_an_unfinished_session(self):
        during = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)
        self.assertEqual(fetch_spy.default_cutoff(during), date(2026, 12, 27))

    def test_default_cutoff_includes_the_close_after_the_session(self):
        after = datetime(2026, 12, 28, 21, 10, tzinfo=timezone.utc)
        self.assertEqual(fetch_spy.default_cutoff(after), date(2026, 12, 28))

    def test_chart_url_has_symbol_and_interval(self):
        url = fetch_spy.chart_url("SPY", "5y")
        self.assertIn("/SPY?", url)
        self.assertIn("interval=1d", url)
        self.assertIn("range=5y", url)


class WriteCsvTests(unittest.TestCase):
    def test_written_csv_loads_with_trade_loader(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        bars = sample_bars(55)
        rows, _ = fetch_spy.parse_chart(make_payload(bars), cutoff=bars[-1][0])
        path = Path(folder.name) / "spy.csv"
        fetch_spy.write_csv(path, rows)
        loaded = trade.load_bars(path)
        self.assertEqual(len(loaded), 55)
        self.assertEqual(loaded[0].day, bars[0][0])
        self.assertEqual(loaded[0].open, trade.Decimal("100.1235"))


if __name__ == "__main__":
    unittest.main()
