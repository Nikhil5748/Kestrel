"""Tests for the monthly 12-month Forward paper rule."""

from __future__ import annotations

import sys
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import contract  # noqa: E402
import forward  # noqa: E402
import ket15  # noqa: E402
import trade  # noqa: E402
from strategy import momentum_target  # noqa: E402
from test_forward import CALENDAR, FakeBroker  # noqa: E402


def history(count=260, end=date(2026, 12, 24), start_price="100", end_price="120"):
    days = []
    day = end
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    days.reverse()
    bars = []
    adjusted = []
    for index, bar_day in enumerate(days):
        close = Decimal(end_price) if index == count - 1 else Decimal(start_price)
        bars.append(trade.Bar(bar_day, close, close + 1, close - 1, close, 1000))
        adjusted.append((bar_day, float(close)))
    return bars, adjusted


class MomentumTests(unittest.TestCase):
    def test_needs_a_full_year(self):
        self.assertIsNone(momentum_target([100.0] * 252))

    def test_higher_close_is_risk_on(self):
        closes = [100.0] * 252 + [101.0]
        self.assertTrue(momentum_target(closes))

    def test_equal_or_lower_close_is_cash(self):
        self.assertFalse(momentum_target([100.0] * 253))
        self.assertFalse(momentum_target([100.0] * 252 + [99.0]))


class PlanTests(unittest.TestCase):
    def test_cash_target_sells_both_funds(self):
        orders = ket15.planned_orders(
            risk_on=False,
            cash=Decimal("100"),
            spy_shares=4,
            sso_shares=10,
            spy_close=Decimal("100"),
            sso_close=Decimal("50"),
        )
        self.assertEqual(
            [(item["symbol"], item["side"], item["shares"]) for item in orders],
            [("SPY", "sell", 4), ("SSO", "sell", 10)],
        )

    def test_risk_on_buys_both_funds_inside_cash(self):
        orders = ket15.planned_orders(
            risk_on=True,
            cash=Decimal("10000"),
            spy_shares=0,
            sso_shares=0,
            spy_close=Decimal("100"),
            sso_close=Decimal("50"),
        )
        self.assertEqual([item["side"] for item in orders], ["buy", "buy"])
        cost = sum(Decimal(item["shares"]) * item["limit_price"] for item in orders)
        self.assertLessEqual(cost, Decimal("10000"))
        self.assertGreater(orders[0]["shares"], 0)
        self.assertGreater(orders[1]["shares"], 0)


class Ket15RunTests(unittest.TestCase):
    def test_risk_on_buys_spy_and_sso(self):
        bars, adjusted = history()
        sso, _ = history(end_price="40", start_price="40")
        state = forward.default_state(strategy_version="ket15")
        broker = FakeBroker(cash="10000.00", equity="10000.00", fill_price="100.00")
        outcome = forward.run_forward(
            broker,
            bars,
            state,
            sso_bars=sso,
            spy_adj=adjusted,
            sleep=lambda seconds: None,
        )
        contract.validate_snapshot(outcome.snapshot)
        self.assertEqual(outcome.snapshot["strategy_version"], "ket15")
        symbols = sorted(order["symbol"] for order in broker.submissions)
        self.assertEqual(symbols, ["SPY", "SSO"])
        self.assertTrue(all(order["side"] == "buy" for order in broker.submissions))
        self.assertEqual(outcome.state.risk_on, True)
        self.assertEqual(outcome.state.rebalance_month, "2026-12")
        self.assertTrue(any(fill.get("symbol") == "SSO" for fill in outcome.snapshot["trades"]))

    def test_risk_off_stays_in_cash(self):
        bars, adjusted = history(end_price="90", start_price="100")
        sso, _ = history(end_price="40", start_price="40")
        state = forward.default_state(strategy_version="ket15")
        broker = FakeBroker()
        outcome = forward.run_forward(
            broker,
            bars,
            state,
            sso_bars=sso,
            spy_adj=adjusted,
            sleep=lambda seconds: None,
        )
        self.assertEqual(broker.submissions, [])
        self.assertEqual(outcome.state.risk_on, False)
        self.assertEqual(outcome.snapshot["trade_count"], 0)

    def test_v1_state_moves_to_the_monthly_rule(self):
        folder_state = forward.default_state()
        self.assertEqual(folder_state.strategy_version, "v1")
        bars, adjusted = history(end_price="90")
        sso, _ = history(end_price="40", start_price="40")
        # load path is covered by writing through save/load in the runner's caller;
        # the live loader is what the weekday job uses.
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.json"
            forward.save_state(path, folder_state)
            loaded = forward.load_live_state(path)
        self.assertEqual(loaded.strategy_version, "ket15")
        outcome = forward.run_forward(
            FakeBroker(),
            bars,
            loaded,
            sso_bars=sso,
            spy_adj=adjusted,
            sleep=lambda seconds: None,
        )
        self.assertEqual(outcome.snapshot["strategy_version"], "ket15")


if __name__ == "__main__":
    unittest.main()
