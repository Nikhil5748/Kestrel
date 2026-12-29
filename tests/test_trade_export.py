"""Tests for the --export CLI option, equity series, and max drawdown."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import types
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import contract  # noqa: E402
import trade  # noqa: E402

FIXTURE = ROOT / "sample_data" / "spy_sample.csv"
START = date(2024, 1, 1)


def make_bars(after_warmup):
    prices = [("100", "100")] * 50 + list(after_warmup)
    return [
        trade.Bar(
            day=START + timedelta(days=offset),
            open=Decimal(open_),
            high=max(Decimal(open_), Decimal(close)),
            low=min(Decimal(open_), Decimal(close)),
            close=Decimal(close),
            volume=1000,
        )
        for offset, (open_, close) in enumerate(prices)
    ]


def scripted_signal(*targets):
    return lambda closes: targets[len(closes) - 50]


class EquitySeriesTests(unittest.TestCase):
    def test_equity_series_matches_final_values(self):
        bars = make_bars([("100", "100"), ("100", "50")])
        result = trade.replay(bars, scripted_signal(True, True))
        self.assertEqual([point.day for point in result.equity], [bars[50].day, bars[51].day])
        self.assertEqual([point.strategy_equity for point in result.equity], [Decimal("10000"), Decimal("5000")])
        self.assertEqual(result.equity[-1].strategy_equity, result.ending_equity)
        self.assertEqual(result.equity[-1].benchmark_equity, result.benchmark_equity)

    def test_max_drawdown_from_strategy_equity(self):
        bars = make_bars([("100", "100"), ("100", "50"), ("100", "125")])
        result = trade.replay(bars, scripted_signal(True, True, True))
        snapshot = trade.build_export(bars, result, updated_at="2024-03-01T00:00:00Z")
        # Peak 10000, fall to 5000 is 50%; the later rise does not undo it.
        self.assertEqual(snapshot["max_drawdown_pct"], 50.0)

    def test_drawdown_uses_prior_peak_not_only_first_value(self):
        bars = make_bars([("100", "100"), ("100", "150"), ("100", "100")])
        result = trade.replay(bars, scripted_signal(True, True, True))
        # Equity: 10000 -> 15000 -> 10000. The fall from the new peak is one third.
        self.assertEqual(
            round(
                float(contract.max_drawdown_pct([point.strategy_equity for point in result.equity])),
                4,
            ),
            33.3333,
        )


class ExportTests(unittest.TestCase):
    def test_fixture_export_matches_contract(self):
        from strategy import target_position

        bars = trade.load_bars(FIXTURE)
        result = trade.replay(bars, target_position)
        snapshot = trade.build_export(bars, result, updated_at="2024-04-20T00:00:00Z")
        contract.validate_snapshot(snapshot)
        self.assertEqual(snapshot["mode"], "historical_backtest")
        self.assertEqual(snapshot["status"], "active")
        self.assertEqual(snapshot["start_date"], bars[50].day.isoformat())
        self.assertEqual(snapshot["updated_at"], "2024-04-20T00:00:00Z")
        self.assertEqual(snapshot["strategy_return_pct"], 0.0)
        self.assertEqual(snapshot["benchmark_return_pct"], 0.0)
        self.assertEqual(snapshot["max_drawdown_pct"], 0.0)
        self.assertEqual(snapshot["trade_count"], 2)
        self.assertEqual(
            snapshot["trades"],
            [
                {"date": "2024-03-11", "side": "buy", "shares": 125, "fill_price": 80.0},
                {"date": "2024-03-21", "side": "sell", "shares": 125, "fill_price": 80.0},
            ],
        )
        self.assertEqual(len(snapshot["equity"]), 30)
        self.assertTrue(all(point["strategy_equity"] == 10000.0 for point in snapshot["equity"]))
        dates = [point["date"] for point in snapshot["equity"]]
        self.assertEqual(dates, sorted(dates))
        self.assertEqual(dates[0], "2024-03-11")
        self.assertEqual(dates[-1], "2024-04-19")


class CliExportTests(unittest.TestCase):
    def run_main(self, *argv, strategy=None):
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.dict(sys.modules, {"strategy": strategy}),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = trade.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_export_writes_json_and_preserves_terminal_output(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        export_path = Path(folder.name) / "out" / "backtest.json"
        from strategy import target_position

        strategy = types.SimpleNamespace(target_position=target_position)
        plain = self.run_main("--csv", str(FIXTURE), strategy=strategy)
        exported = self.run_main("--csv", str(FIXTURE), "--export", str(export_path), strategy=strategy)
        self.assertEqual(plain[0], 0)
        self.assertEqual(exported[0], 0)
        self.assertEqual(exported[2], "")
        self.assertEqual(exported[1], plain[1])
        data = json.loads(export_path.read_text(encoding="utf-8"))
        contract.validate_snapshot(data)
        self.assertEqual(data["trade_count"], 2)
        self.assertEqual(data["start_date"], "2024-03-11")
        self.assertEqual(data["strategy_version"], "v1")

    def test_export_failure_exits_nonzero(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        code, out, err = self.run_main(
            "--csv", str(FIXTURE), "--export", folder.name, strategy=types.SimpleNamespace(target_position=lambda closes: None)
        )
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("cannot write", err)

    def test_empty_strategy_version_is_rejected(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        export_path = Path(folder.name) / "backtest.json"
        code, out, err = self.run_main(
            "--csv",
            str(FIXTURE),
            "--export",
            str(export_path),
            "--strategy-version",
            "",
            strategy=types.SimpleNamespace(target_position=lambda closes: None),
        )
        self.assertEqual(code, 1)
        self.assertIn("strategy_version", err)
        self.assertFalse(export_path.exists())


if __name__ == "__main__":
    unittest.main()
