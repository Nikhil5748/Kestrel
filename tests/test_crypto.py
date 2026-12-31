"""Tests for the Bitcoin momentum rule and paper runner."""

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
import crypto  # noqa: E402
from crypto_strategy import target_position  # noqa: E402


def closes(last: str, earlier: str, days: int = 40):
    start = date(2026, 11, 1)
    bars = []
    for offset in range(days):
        price = Decimal(earlier) if offset < days - 1 else Decimal(last)
        bars.append((start + timedelta(days=offset), price))
    return bars


class FakeCrypto:
    def __init__(self, *, cash="10000", equity="10000", qty="0"):
        self.cash = cash
        self.equity = equity
        self.qty = qty
        self.orders = {}
        self.submitted = []

    def get_account(self):
        return {"cash": self.cash, "equity": self.equity}

    def get_positions(self):
        if Decimal(self.qty) == 0:
            return []
        return [{"symbol": "BTCUSD", "qty": self.qty}]

    def get_order_by_client_order_id(self, client_order_id):
        return self.orders.get(client_order_id)

    def submit_order(self, payload):
        self.submitted.append(payload)
        price = Decimal("50000")
        if payload["side"] == "buy":
            filled = (Decimal(payload["notional"]) / price).quantize(Decimal("0.0001"))
            self.qty = str(filled)
            self.cash = "0"
        else:
            filled = Decimal(payload["qty"])
            self.qty = "0"
            self.cash = self.equity
        order = {
            "client_order_id": payload["client_order_id"],
            "status": "filled",
            "side": payload["side"],
            "filled_qty": str(filled),
            "filled_avg_price": str(price),
            "filled_at": "2026-12-30T00:20:00Z",
        }
        self.orders[payload["client_order_id"]] = order
        return order


class StrategyTests(unittest.TestCase):
    def test_holds_bitcoin_only_when_the_30_day_change_is_up(self):
        self.assertIsNone(target_position([100.0] * 30))
        self.assertTrue(target_position([100.0] * 30 + [101.0]))
        self.assertFalse(target_position([100.0] * 30 + [99.0]))
        self.assertFalse(target_position([100.0] * 31))


class RunnerTests(unittest.TestCase):
    def test_cash_signal_starts_the_run_without_an_order(self):
        broker = FakeCrypto()
        snapshot, state, _ = crypto.run_crypto(
            broker,
            closes("90", "100"),
            crypto.CryptoState(),
            session=date(2026, 12, 30),
            sleep=lambda _: None,
        )
        contract.validate_snapshot(snapshot)
        self.assertEqual(snapshot["mode"], "crypto_paper")
        self.assertEqual(snapshot["status"], "active")
        self.assertEqual(broker.submitted, [])
        self.assertEqual(state.decisions[-1]["reason"], "target_unchanged")
        self.assertEqual(snapshot["equity"][-1]["strategy_equity"], 10000.0)

    def test_up_signal_buys_bitcoin_with_most_of_the_cash(self):
        broker = FakeCrypto()
        snapshot, state, _ = crypto.run_crypto(
            broker,
            closes("110", "100"),
            crypto.CryptoState(),
            session=date(2026, 12, 30),
            sleep=lambda _: None,
        )
        contract.validate_snapshot(snapshot)
        self.assertEqual(len(broker.submitted), 1)
        self.assertEqual(broker.submitted[0]["notional"], "9800.00")
        self.assertEqual(snapshot["trade_count"], 1)
        self.assertEqual(state.decisions[-1]["action"], "buy")
        self.assertGreater(snapshot["trades"][0]["shares"], 0)


if __name__ == "__main__":
    unittest.main()
