"""Tests for the one-day hold test."""

from __future__ import annotations

import unittest
from datetime import date, timedelta
from decimal import Decimal

from test_forward import FakeBroker, make_bars

import contract
import day_test
import forward
import paper


class DayBroker(FakeBroker):
    def __init__(self):
        super().__init__(fill_price="100.00")
        self.now = paper.parse_timestamp("2026-12-30T20:00:00Z")

    def get_clock(self):
        return {"is_open": True, "timestamp": self.now.isoformat(), "next_close": "2026-12-30T21:00:00Z"}

    def get_calendar(self, start=None, end=None):
        return [{"date": "2026-12-29", "close": "16:00"}, {"date": "2026-12-30", "close": "16:00"}]

    def submit_order(self, payload):
        order = super().submit_order(payload)
        order["filled_at"] = self.now.isoformat()
        self.positions = [{"symbol": "SPY", "qty": payload["qty"]}] if payload["side"] == "buy" else []
        return order

    def sleep(self, seconds):
        self.now += timedelta(seconds=seconds)


class DayTestTests(unittest.TestCase):
    def setUp(self):
        self.broker = DayBroker()
        self.bars = make_bars(last_close="100", end=date(2026, 12, 29))
        self.state = forward.run_forward(self.broker, self.bars, forward.default_state()).state

    def test_buys_holds_and_sells_before_close(self):
        exit_at = day_test.enter(self.broker, self.state, Decimal("100"), self.broker.sleep)
        day_test.enter(self.broker, self.state, Decimal("100"), self.broker.sleep)
        normal = forward.run_forward(self.broker, self.bars, self.state)
        self.assertEqual(len(self.broker.submissions), 1)
        self.assertIs(normal.state, self.state)

        self.broker.equity = "10050.00"
        calls = []

        def publish():
            calls.append(1)
            raise RuntimeError("push failed")

        day_test.hold(self.broker, self.state, exit_at, publish, self.broker.sleep)
        self.assertTrue(calls)
        self.assertEqual(self.broker.now, paper.parse_timestamp("2026-12-30T20:58:00Z"))
        snapshot = forward.build_active_snapshot(self.state)
        contract.validate_snapshot(snapshot)
        self.assertEqual([t["side"] for t in snapshot["trades"]], ["buy", "sell"])
        self.assertEqual(snapshot["equity"][-1]["strategy_equity"], 10050.0)

    def test_refuses_other_days(self):
        self.broker.now += timedelta(days=1)
        with self.assertRaises(ValueError):
            day_test.enter(self.broker, self.state, Decimal("100"), self.broker.sleep)
        self.assertEqual(self.broker.submissions, [])
