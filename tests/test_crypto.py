"""Tests for the Bitcoin momentum rule and paper runner."""

from __future__ import annotations

import sys
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import contract  # noqa: E402
import crypto  # noqa: E402
from crypto_strategy import LOOKBACK_BARS, rule_for, target_position  # noqa: E402


def closes(last: str, earlier: str, bars: int = LOOKBACK_BARS + 4):
    start = date(2026, 12, 31)
    rows = []
    for offset in range(bars):
        price = Decimal(earlier) if offset < bars - 1 else Decimal(last)
        rows.append((start + timedelta(days=offset), price))
    return rows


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
        self.assertIsNone(target_position([100.0] * LOOKBACK_BARS))
        self.assertTrue(target_position([100.0] * LOOKBACK_BARS + [101.0]))
        self.assertFalse(target_position([100.0] * LOOKBACK_BARS + [99.0]))
        self.assertFalse(target_position([100.0] * (LOOKBACK_BARS + 1)))

    def test_aggressive_rule_uses_the_15_minute_change(self):
        lookback = int(rule_for("aggressive")["lookback"])
        self.assertEqual(rule_for("aggressive")["version"], "aggressive")
        self.assertTrue(target_position([100.0] * lookback + [101.0], lookback))
        self.assertFalse(target_position([100.0] * lookback + [99.0], lookback))
        self.assertEqual(rule_for("nope")["version"], "btc3")

    def test_mode_file_keeps_only_the_two_known_rules(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "crypto_mode.json"
            self.assertEqual(crypto.load_mode(path), "btc3")
            self.assertEqual(crypto.save_mode("aggressive", path), "aggressive")
            self.assertEqual(crypto.load_mode(path), "aggressive")
            self.assertEqual(crypto.save_mode("nope", path), "btc3")
            self.assertEqual(crypto.load_mode(path), "btc3")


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

    def test_later_slot_can_sell_when_the_30_day_trend_turns_down(self):
        broker = FakeCrypto(cash="200", equity="10000", qty="0.1960")
        state = crypto.CryptoState(start_date="2026-12-31", opening_equity=10000.0, benchmark_qty=0.2)
        snapshot, state, _ = crypto.run_crypto(
            broker,
            closes("90", "100"),
            state,
            session=date(2026, 12, 31),
            sleep=lambda _: None,
            slot="2026-12-31T0620",
        )
        contract.validate_snapshot(snapshot)
        self.assertEqual(broker.submitted[0]["side"], "sell")
        self.assertEqual(state.last_slot, "2026-12-31T0620")

    def test_aggressive_mode_buys_when_the_15_minute_close_is_up(self):
        broker = FakeCrypto()
        snapshot, state, _ = crypto.run_crypto(
            broker,
            closes("110", "100", bars=5),
            crypto.CryptoState(),
            session=date(2026, 12, 30),
            sleep=lambda _: None,
            slot="2026-12-30T1200",
            mode="aggressive",
        )
        contract.validate_snapshot(snapshot)
        self.assertEqual(snapshot["strategy_version"], "aggressive")
        self.assertEqual(broker.submitted[0]["side"], "buy")
        self.assertEqual(state.decisions[-1]["action"], "buy")

    def test_aggressive_mode_sells_when_the_15_minute_close_is_down(self):
        broker = FakeCrypto(cash="200", equity="10000", qty="0.1960")
        state = crypto.CryptoState(start_date="2026-12-31", opening_equity=10000.0, benchmark_qty=0.2)
        snapshot, state, _ = crypto.run_crypto(
            broker,
            closes("90", "100", bars=5),
            state,
            session=date(2026, 12, 31),
            sleep=lambda _: None,
            slot="2026-12-31T1205",
            mode="aggressive",
        )
        contract.validate_snapshot(snapshot)
        self.assertEqual(broker.submitted[0]["side"], "sell")
        self.assertEqual(state.strategy_version, "aggressive")

    def test_leftover_dust_does_not_block_a_bitcoin_buy(self):
        broker = FakeCrypto(cash="9920.68", equity="9924.51", qty="0.000077837")
        state = crypto.CryptoState(start_date="2026-12-31", opening_equity=10000.0, benchmark_qty=0.2)
        snapshot, state, _ = crypto.run_crypto(
            broker,
            closes("110", "100", bars=5),
            state,
            session=date(2026, 12, 31),
            sleep=lambda _: None,
            slot="2026-12-31T1940",
            mode="aggressive",
        )
        contract.validate_snapshot(snapshot)
        self.assertEqual(broker.submitted[0]["side"], "buy")
        self.assertEqual(state.decisions[-1]["reason"], "target_long")

    def test_aggressive_mode_still_trades_when_already_holding_an_up_signal(self):
        broker = FakeCrypto(cash="200", equity="10000", qty="0.1960")
        state = crypto.CryptoState(start_date="2026-12-31", opening_equity=10000.0, benchmark_qty=0.2)
        snapshot, state, _ = crypto.run_crypto(
            broker,
            closes("110", "100", bars=5),
            state,
            session=date(2026, 12, 31),
            sleep=lambda _: None,
            slot="2026-12-31T1210",
            mode="aggressive",
        )
        contract.validate_snapshot(snapshot)
        self.assertEqual([order["side"] for order in broker.submitted], ["sell", "buy"])

    def test_aggressive_mode_still_trades_when_already_in_cash_on_a_down_signal(self):
        broker = FakeCrypto()
        snapshot, state, _ = crypto.run_crypto(
            broker,
            closes("90", "100", bars=5),
            crypto.CryptoState(),
            session=date(2026, 12, 31),
            sleep=lambda _: None,
            slot="2026-12-31T1215",
            mode="aggressive",
        )
        contract.validate_snapshot(snapshot)
        self.assertEqual([order["side"] for order in broker.submitted], ["buy", "sell"])
        self.assertEqual(state.decisions[-1]["action"], "sell")


if __name__ == "__main__":
    unittest.main()
