"""Tests for the trade.py CLI, CSV validation, and paper-trading replay."""

from __future__ import annotations

import contextlib
import io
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

import trade  # noqa: E402

HEADER = "date,open,high,low,close,volume"
START = date(2024, 1, 1)


def make_bars(after_warmup):
    """Build 50 warm-up bars at 100, then one bar per (open, close) pair."""
    prices = [("100", "100")] * 50 + list(after_warmup)
    bars = []
    for offset, (open_, close) in enumerate(prices):
        open_, close = Decimal(open_), Decimal(close)
        bars.append(
            trade.Bar(
                day=START + timedelta(days=offset),
                open=open_,
                high=max(open_, close),
                low=min(open_, close),
                close=close,
                volume=1000,
            )
        )
    return bars


def scripted_signal(*targets):
    """Return the given targets in order, one per bar from row 51."""
    return lambda closes: targets[len(closes) - 50]


def make_rows(count=51):
    return [
        f"{START + timedelta(days=offset)},100,101,99,100,1000"
        for offset in range(count)
    ]


class ReplayTests(unittest.TestCase):
    def test_buy_fills_at_next_open_with_whole_shares(self):
        # The signal turns True on the closes before row 52, whose open is 30.
        bars = make_bars([("10", "20"), ("30", "40"), ("50", "60")])
        result = trade.replay(bars, scripted_signal(False, True, True))
        self.assertEqual(
            result.fills,
            [trade.Fill(bars[51].day, "BUY", 333, Decimal("30"), Decimal("10"))],
        )

    def test_signal_sees_closes_through_previous_bar_only(self):
        bars = make_bars([("1", "11"), ("2", "12"), ("3", "13")])
        seen = []

        def signal(closes):
            seen.append(list(closes))
            return None

        trade.replay(bars, signal)
        warmup = [100.0] * 50
        self.assertEqual(seen, [warmup, warmup + [11.0], warmup + [11.0, 12.0]])

    def test_repeated_target_makes_no_second_order(self):
        # Leftover cash of 10 could buy more at 5, but the target repeats.
        bars = make_bars([("30", "30"), ("5", "5"), ("5", "5")])
        result = trade.replay(bars, scripted_signal(True, True, True))
        self.assertEqual(len(result.fills), 1)
        self.assertEqual(result.shares, 333)
        self.assertEqual(result.cash, Decimal("10"))

    def test_repeated_false_target_sells_once(self):
        bars = make_bars([("100", "100")] * 4)
        result = trade.replay(bars, scripted_signal(True, False, False, False))
        self.assertEqual([fill.side for fill in result.fills], ["BUY", "SELL"])

    def test_sell_returns_proceeds_to_cash(self):
        bars = make_bars([("30", "30"), ("40", "999")])
        result = trade.replay(bars, scripted_signal(True, False))
        # 333 shares sold at 40, plus 10 left over from the buy.
        self.assertEqual(result.fills[-1].side, "SELL")
        self.assertEqual(result.fills[-1].shares, 333)
        self.assertEqual(result.shares, 0)
        self.assertEqual(result.cash, Decimal("13330"))
        self.assertEqual(result.ending_equity, Decimal("13330"))
        self.assertEqual(result.pnl, Decimal("3330"))
        self.assertEqual(result.return_pct, Decimal("33.3"))

    def test_reentry_uses_all_proceeds(self):
        bars = make_bars([("100", "100"), ("200", "200"), ("50", "50")])
        result = trade.replay(bars, scripted_signal(True, False, True))
        self.assertEqual([fill.shares for fill in result.fills], [100, 100, 400])
        self.assertEqual(result.cash, Decimal("0"))

    def test_false_target_without_holdings_makes_no_trade(self):
        bars = make_bars([("100", "100")] * 2)
        result = trade.replay(bars, scripted_signal(False, False))
        self.assertEqual(result.fills, [])
        self.assertEqual(result.ending_equity, Decimal("10000"))

    def test_none_target_keeps_current_position(self):
        bars = make_bars([("100", "100")] * 3)
        result = trade.replay(bars, scripted_signal(True, None, True))
        self.assertEqual(len(result.fills), 1)
        self.assertEqual(result.shares, 100)

    def test_price_above_cash_makes_no_fill(self):
        bars = make_bars([("10000.01", "10000.01")])
        result = trade.replay(bars, scripted_signal(True))
        self.assertEqual(result.fills, [])
        self.assertEqual(result.cash, Decimal("10000"))

    def test_last_close_marks_open_holdings_without_a_sale(self):
        bars = make_bars([("30", "30"), ("35", "45")])
        result = trade.replay(bars, scripted_signal(True, True))
        self.assertEqual(len(result.fills), 1)
        self.assertEqual(result.shares, 333)
        # 333 shares at the final close of 45, plus 10 cash.
        self.assertEqual(result.ending_equity, Decimal("14995"))

    def test_benchmark_starts_at_row_51_open(self):
        # Warm-up bars open at 100 and row 52 opens at 60; only row 51 is 30.
        bars = make_bars([("30", "35"), ("60", "45")])
        result = trade.replay(bars, scripted_signal(False, False))
        self.assertEqual(result.benchmark_shares, 333)
        self.assertEqual(result.benchmark_equity, Decimal("14995"))
        self.assertEqual(result.benchmark_return_pct, Decimal("49.95"))

    def test_decimal_prices_stay_exact(self):
        bars = make_bars([("0.10", "0.10"), ("0.30", "0.30")])
        result = trade.replay(bars, scripted_signal(True, False))
        self.assertEqual(result.fills[0].shares, 100000)
        self.assertEqual(result.cash, Decimal("30000"))

    def test_too_few_bars_is_rejected(self):
        with self.assertRaises(ValueError):
            trade.replay(make_bars([]), scripted_signal())


class CsvTestCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "bars.csv"

    def write(self, rows, header=HEADER):
        self.path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
        return self.path


class LoadBarsTests(CsvTestCase):
    def test_valid_file(self):
        rows = make_rows()
        rows[0] = "2024-01-01,100.25,101.5,99,100.75,0"
        bars = trade.load_bars(self.write(rows))
        self.assertEqual(len(bars), 51)
        self.assertEqual(
            bars[0],
            trade.Bar(
                START,
                Decimal("100.25"),
                Decimal("101.5"),
                Decimal("99"),
                Decimal("100.75"),
                0,
            ),
        )

    def test_wrong_header(self):
        path = self.write(make_rows(), header="day,open,high,low,close,volume")
        with self.assertRaisesRegex(trade.CsvError, "header"):
            trade.load_bars(path)

    def test_empty_file(self):
        self.path.write_text("", encoding="utf-8")
        with self.assertRaisesRegex(trade.CsvError, "header"):
            trade.load_bars(self.path)

    def test_too_few_rows(self):
        with self.assertRaisesRegex(trade.CsvError, "at least 51 rows, got 50"):
            trade.load_bars(self.write(make_rows(50)))

    def test_dates_must_strictly_increase(self):
        for bad_day in ("2024-01-01", "2023-12-31"):
            with self.subTest(bad_day=bad_day):
                rows = make_rows()
                rows[1] = f"{bad_day},100,101,99,100,1000"
                with self.assertRaisesRegex(trade.CsvError, "line 3: .*increasing"):
                    trade.load_bars(self.write(rows))

    def test_bad_rows(self):
        cases = {
            "slash date": ("01/01/2024,100,101,99,100,1000", "date"),
            "compact date": ("20240101,100,101,99,100,1000", "date"),
            "impossible date": ("2024-02-30,100,101,99,100,1000", "date"),
            "text price": ("2024-01-01,abc,101,99,100,1000", "open"),
            "blank price": ("2024-01-01,100,,99,100,1000", "high"),
            "zero price": ("2024-01-01,100,101,0,100,1000", "low"),
            "negative price": ("2024-01-01,100,101,99,-1,1000", "close"),
            "nan price": ("2024-01-01,100,101,99,nan,1000", "close"),
            "infinite price": ("2024-01-01,inf,101,99,100,1000", "open"),
            "fractional volume": ("2024-01-01,100,101,99,100,1.5", "volume"),
            "negative volume": ("2024-01-01,100,101,99,100,-1", "volume"),
            "missing column": ("2024-01-01,100,101,99,100", "columns"),
            "extra column": ("2024-01-01,100,101,99,100,1000,SPY", "columns"),
        }
        for name, (row, message) in cases.items():
            with self.subTest(name):
                rows = make_rows()
                rows[0] = row
                with self.assertRaisesRegex(trade.CsvError, f"line 2: .*{message}"):
                    trade.load_bars(self.write(rows))


class MainTests(CsvTestCase):
    def run_main(self, *argv, strategy=None):
        """Run the CLI with a stand-in strategy module (None blocks the import)."""
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.dict(sys.modules, {"strategy": strategy}),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = trade.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_missing_file_exits_nonzero(self):
        code, out, err = self.run_main("--csv", str(self.path))
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("cannot read", err)

    def test_invalid_csv_exits_nonzero_before_importing_strategy(self):
        code, out, err = self.run_main("--csv", str(self.write(make_rows(50))))
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("at least 51 rows", err)

    def test_missing_argument_exits_nonzero(self):
        with self.assertRaises(SystemExit) as caught:
            self.run_main()
        self.assertEqual(caught.exception.code, 2)

    def test_report_shows_fills_and_summary(self):
        rows = make_rows(50)
        rows += ["2024-03-01,30,30,30,30,1000", "2024-03-02,20,20,20,20,1000"]
        path = self.write(rows)
        strategy = types.SimpleNamespace(target_position=scripted_signal(True, False))
        code, out, err = self.run_main("--csv", str(path), strategy=strategy)
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(out, r"2024-03-01  BUY   333 shares @ \$30\.00")
        self.assertRegex(out, r"2024-03-02  SELL  333 shares @ \$20\.00")
        self.assertRegex(out, r"Trades \(fills\): +2\n")
        self.assertRegex(out, r"Ending equity: +\$6,670\.00\n")
        self.assertRegex(out, r"P&L: +-\$3,330\.00\n")
        self.assertRegex(out, r" Return: +-33\.30%\n")
        self.assertRegex(out, r"Benchmark return: +-33\.30%\n")
        # The same input always gives the same report.
        self.assertEqual(
            self.run_main("--csv", str(path), strategy=strategy)[1], out
        )


if __name__ == "__main__":
    unittest.main()
