"""Tests for the forward paper runner, state, and snapshot export."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import contract  # noqa: E402
import forward  # noqa: E402
import trade  # noqa: E402

CALENDAR = [
    {"date": "2026-12-23", "open": "09:30", "close": "16:00"},
    {"date": "2026-12-24", "open": "09:30", "close": "13:00"},
    {"date": "2026-12-28", "open": "09:30", "close": "16:00"},
]


def make_bars(last_close="200", end=date(2026, 12, 24), count=51):
    days = []
    day = end
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    days.reverse()
    bars = []
    for index, bar_day in enumerate(days):
        close = Decimal(last_close) if index == count - 1 else Decimal("100")
        bars.append(trade.Bar(bar_day, close, close + 1, close - 1, close, 1000))
    return bars


class FakeBroker:
    def __init__(
        self,
        *,
        is_open=True,
        equity="10000.00",
        cash="10000.00",
        positions=None,
        open_orders=None,
        fill_price="100.00",
    ):
        self.is_open = is_open
        self.equity = equity
        self.cash = cash
        self.positions = positions or []
        self.open_orders = open_orders or []
        self.fill_price = fill_price
        self.orders = {}
        self.submissions = []

    def get_clock(self):
        return {"is_open": self.is_open, "timestamp": "2026-12-28T15:00:00Z"}

    def get_account(self):
        return {"equity": self.equity, "cash": self.cash}

    def get_positions(self):
        return self.positions

    def get_open_orders(self):
        return self.open_orders

    def get_calendar(self, start=None, end=None):
        return CALENDAR

    def get_order_by_client_order_id(self, cid):
        return self.orders.get(cid)

    def submit_order(self, payload):
        self.submissions.append(dict(payload))
        order = {
            "id": f"order-{len(self.submissions)}",
            "client_order_id": payload["client_order_id"],
            "symbol": payload["symbol"],
            "side": payload["side"],
            "qty": payload["qty"],
            "status": "filled",
            "filled_qty": payload["qty"],
            "filled_avg_price": self.fill_price,
            "filled_at": "2026-12-28T15:01:00Z",
        }
        self.orders[payload["client_order_id"]] = order
        return order

    def get_order(self, order_id):
        for order in self.orders.values():
            if order["id"] == order_id:
                return order
        return None


class RunForwardTests(unittest.TestCase):
    def test_close_mark_updates_the_buy_and_hold_value(self):
        state = forward.default_state()
        started = forward.run_forward(FakeBroker(fill_price="200.00"), make_bars(last_close="200"), state)
        bars = make_bars(last_close="200", end=date(2026, 12, 28))
        bars[-1] = trade.Bar(date(2026, 12, 28), Decimal("190"), Decimal("191"), Decimal("189"), Decimal("190"), 1000)
        broker = FakeBroker(is_open=False, equity="10010.00")
        outcome = forward.mark_close(broker, bars, started.state)
        contract.validate_snapshot(outcome.snapshot)
        # 50 shares bought at the 200 start, marked at the 190 close, plus the leftover cash.
        self.assertEqual(outcome.snapshot["equity"][-1]["benchmark_equity"], 9500.0)
        self.assertEqual(outcome.snapshot["equity"][-1]["strategy_equity"], 10010.0)
        self.assertEqual(outcome.snapshot["benchmark_return_pct"], -5.0)
        self.assertEqual(broker.submissions, [])

    def test_close_mark_waits_until_the_market_is_closed(self):
        state = forward.default_state()
        started = forward.run_forward(FakeBroker(fill_price="200.00"), make_bars(last_close="200"), state)
        broker = FakeBroker(is_open=True)
        outcome = forward.mark_close(broker, make_bars(last_close="200", end=date(2026, 12, 28)), started.state)
        self.assertIs(outcome.state, started.state)
        self.assertIn("market is still open", outcome.lines[0])
        self.assertEqual(broker.submissions, [])

    def test_closed_market_before_start_exports_pending(self):
        state = forward.default_state()
        outcome = forward.run_forward(FakeBroker(is_open=False), make_bars(), state)
        self.assertTrue(outcome.is_pending)
        self.assertEqual(outcome.snapshot["status"], "pending")
        self.assertEqual(outcome.snapshot["mode"], "forward_paper")
        self.assertIsNone(outcome.snapshot["start_date"])
        self.assertEqual(outcome.snapshot["equity"], [])
        self.assertEqual(outcome.snapshot["trades"], [])
        contract.validate_snapshot(outcome.snapshot)
        self.assertIs(outcome.state, state)

    def test_open_buy_starts_run_and_records_fill_and_decision(self):
        state = forward.default_state()
        broker = FakeBroker(fill_price="200.00")
        outcome = forward.run_forward(broker, make_bars(last_close="200"), state)
        snapshot = outcome.snapshot
        contract.validate_snapshot(snapshot)
        self.assertEqual(snapshot["status"], "active")
        self.assertEqual(snapshot["start_date"], "2026-12-28")
        self.assertEqual(snapshot["trade_count"], 1)
        self.assertEqual(
            snapshot["trades"],
            [{"date": "2026-12-28", "side": "buy", "shares": 49, "fill_price": 200.0}],
        )
        self.assertEqual(snapshot["strategy_return_pct"], 0.0)
        self.assertEqual(snapshot["benchmark_return_pct"], 0.0)
        self.assertEqual(snapshot["max_drawdown_pct"], 0.0)
        self.assertEqual(snapshot["equity"], [
            {"date": "2026-12-28", "strategy_equity": 10000.0, "benchmark_equity": 10000.0}
        ])
        self.assertEqual(len(broker.submissions), 1)
        # The buy is sized at its limit price (2% above the 200 close), not at the close.
        self.assertEqual(broker.submissions[0]["qty"], "49")
        self.assertEqual(broker.submissions[0]["side"], "buy")
        self.assertEqual(broker.submissions[0]["type"], "limit")
        self.assertEqual(broker.submissions[0]["limit_price"], "204.00")
        self.assertEqual(outcome.state.opening_equity, 10000.0)
        self.assertEqual(outcome.state.benchmark_start_price, 200.0)
        self.assertEqual(outcome.state.benchmark_shares, 50)
        self.assertEqual(len(outcome.state.decisions), 1)
        decision = outcome.state.decisions[0]
        self.assertEqual(decision["session"], "2026-12-28")
        self.assertEqual(decision["signal_date"], "2026-12-24")
        self.assertEqual(decision["action"], "buy")
        self.assertEqual(decision["shares"], 49)
        self.assertEqual(decision["limit_price"], 204.0)

    def test_buy_cannot_cost_more_than_cash(self):
        for cash, close in (
            ("10000.00", "200"),
            ("10000.00", "738.58"),
            ("9999.99", "100.01"),
            ("204.00", "200"),
            ("203.99", "200"),
            ("0.00", "200"),
        ):
            with self.subTest(cash=cash, close=close):
                broker = FakeBroker(cash=cash)
                outcome = forward.run_forward(
                    broker, make_bars(last_close=close), forward.default_state()
                )
                decision = outcome.state.decisions[0]
                if not broker.submissions:
                    self.assertEqual(decision["reason"], "insufficient_cash")
                    self.assertLess(Decimal(cash), Decimal(close) * Decimal("1.02"))
                    continue
                order = broker.submissions[0]
                limit_price = Decimal(order["limit_price"])
                # The broker never fills a buy above its limit price.
                self.assertLessEqual(int(order["qty"]) * limit_price, Decimal(cash))
                self.assertGreater((int(order["qty"]) + 1) * limit_price, Decimal(cash))
                self.assertLessEqual(limit_price, Decimal(close) * Decimal("1.02"))
                self.assertGreater(limit_price, Decimal(close))

    def test_buy_ignores_borrowing_power(self):
        class MarginBroker(FakeBroker):
            def get_account(self):
                return {"equity": "10000.00", "buying_power": "20000.00"}

        broker = MarginBroker()
        outcome = forward.run_forward(broker, make_bars(last_close="200"), forward.default_state())
        self.assertEqual(broker.submissions, [])
        self.assertEqual(outcome.state.decisions[0]["reason"], "insufficient_cash")

    def test_buy_that_ends_part_filled_records_the_filled_shares(self):
        class PartFillBroker(FakeBroker):
            """Accepts a buy, then lets it expire with only 20 shares filled."""

            def submit_order(self, payload):
                order = super().submit_order(payload)
                order.update(status="accepted", filled_qty="0", filled_avg_price=None, filled_at=None)
                self.open_orders = [order]
                return order

            def expire(self):
                for order in self.orders.values():
                    order.update(
                        status="expired",
                        filled_qty="20",
                        filled_avg_price="203.50",
                        updated_at="2026-12-28T21:00:00Z",
                    )
                self.open_orders = []
                self.is_open = False

        broker = PartFillBroker()
        bars = make_bars(last_close="200")
        first = forward.run_forward(
            broker, bars, forward.default_state(), sleep=lambda seconds: None
        )
        self.assertEqual(first.snapshot["trade_count"], 0)
        broker.expire()
        later = forward.run_forward(broker, bars, first.state)
        contract.validate_snapshot(later.snapshot)
        self.assertEqual(
            later.snapshot["trades"],
            [{"date": "2026-12-28", "side": "buy", "shares": 20, "fill_price": 203.5}],
        )

    def test_repeated_run_reuses_order_and_decision(self):
        state = forward.default_state()
        broker = FakeBroker(fill_price="200.00")
        first = forward.run_forward(broker, make_bars(last_close="200"), state)
        second = forward.run_forward(broker, make_bars(last_close="200"), first.state)
        self.assertEqual(len(broker.submissions), 1)
        self.assertEqual(second.snapshot["trade_count"], 1)
        self.assertEqual(len(second.state.decisions), 1)
        self.assertEqual(len(second.state.recorded_fills), 1)
        contract.validate_snapshot(second.snapshot)

    def test_no_trade_decision_starts_active_run_with_zero_fills(self):
        state = forward.default_state()
        broker = FakeBroker()
        outcome = forward.run_forward(broker, make_bars(last_close="100"), state)
        contract.validate_snapshot(outcome.snapshot)
        self.assertEqual(outcome.snapshot["status"], "active")
        self.assertEqual(outcome.snapshot["trade_count"], 0)
        self.assertEqual(outcome.snapshot["trades"], [])
        self.assertEqual(broker.submissions, [])
        decision = outcome.state.decisions[0]
        self.assertEqual(decision["action"], "no_trade")
        self.assertEqual(decision["reason"], "target_unchanged")

    def test_pending_order_blocks_new_order(self):
        state = forward.default_state()
        broker = FakeBroker(open_orders=[{"symbol": "SPY", "status": "new"}])
        outcome = forward.run_forward(broker, make_bars(last_close="200"), state)
        self.assertEqual(broker.submissions, [])
        self.assertEqual(outcome.state.decisions[0]["reason"], "pending_order")
        self.assertEqual(outcome.snapshot["trade_count"], 0)

    def test_stale_data_does_not_start_run(self):
        state = forward.default_state()
        broker = FakeBroker(fill_price="200.00")
        outcome = forward.run_forward(broker, make_bars(last_close="200", end=date(2026, 12, 23)), state)
        self.assertTrue(outcome.is_pending)
        self.assertEqual(outcome.snapshot["status"], "pending")
        self.assertEqual(broker.submissions, [])
        self.assertEqual(state.decisions, [])

    def test_stale_data_records_no_trade_after_start(self):
        state = forward.default_state()
        broker = FakeBroker(fill_price="200.00")
        started = forward.run_forward(broker, make_bars(last_close="200"), state)
        stale = forward.run_forward(
            broker, make_bars(last_close="200", end=date(2026, 12, 23)), started.state
        )
        contract.validate_snapshot(stale.snapshot)
        self.assertEqual(len(broker.submissions), 1)
        self.assertEqual(stale.state.decisions[-1]["action"], "no_trade")
        self.assertEqual(stale.state.decisions[-1]["reason"], "stale_data")

    def test_sell_path_sells_whole_position(self):
        state = forward.default_state()
        broker = FakeBroker(
            equity="10000.00",
            cash="0.00",
            positions=[{"symbol": "SPY", "qty": "50"}],
            fill_price="100.00",
        )
        outcome = forward.run_forward(broker, make_bars(last_close="100"), state)
        contract.validate_snapshot(outcome.snapshot)
        self.assertEqual(len(broker.submissions), 1)
        self.assertEqual(broker.submissions[0]["side"], "sell")
        self.assertEqual(broker.submissions[0]["qty"], "50")
        self.assertEqual(broker.submissions[0]["type"], "market")
        self.assertNotIn("limit_price", broker.submissions[0])
        self.assertEqual(outcome.snapshot["trades"][0]["side"], "sell")
        self.assertEqual(outcome.snapshot["trades"][0]["shares"], 50)

    def test_closed_market_after_start_exports_active_without_trades(self):
        state = forward.default_state()
        started = forward.run_forward(FakeBroker(fill_price="200.00"), make_bars(last_close="200"), state)
        closed_broker = FakeBroker(is_open=False)
        outcome = forward.run_forward(closed_broker, make_bars(last_close="200"), started.state)
        contract.validate_snapshot(outcome.snapshot)
        self.assertEqual(outcome.snapshot["status"], "active")
        self.assertEqual(outcome.snapshot["trade_count"], 1)
        self.assertEqual(closed_broker.submissions, [])
        self.assertIs(outcome.state, started.state)

    def test_waits_briefly_for_an_order_to_fill(self):
        class DelayedBroker(FakeBroker):
            """Reports an order as accepted until its third status check."""

            checks = 0

            def get_order(self, order_id):
                order = dict(super().get_order(order_id))
                self.checks += 1
                if self.checks < 3:
                    order.update(status="accepted", filled_qty="0", filled_avg_price=None)
                return order

        waits = []
        outcome = forward.run_forward(
            DelayedBroker(fill_price="200.00"),
            make_bars(last_close="200"),
            forward.default_state(),
            sleep=waits.append,
        )
        self.assertEqual(waits, [forward.FILL_CHECK_DELAY] * 2)
        self.assertEqual(outcome.snapshot["trade_count"], 1)

    def test_fill_that_arrives_after_the_run_is_recorded_later(self):
        class SlowBroker(FakeBroker):
            """Accepts orders at once and fills them only when fill() is called."""

            def submit_order(self, payload):
                order = super().submit_order(payload)
                self.filled_order = dict(order)
                order.update(status="accepted", filled_qty="0", filled_avg_price=None, filled_at=None)
                self.open_orders = [order]
                return order

            def fill(self):
                self.orders[self.filled_order["client_order_id"]] = self.filled_order
                self.open_orders = []
                self.positions = [{"symbol": "SPY", "qty": self.filled_order["qty"]}]
                self.cash = "0.00"

        bars = make_bars(last_close="200")
        stale_bars = make_bars(last_close="200", end=date(2026, 12, 23))
        for name, is_open, later_bars in (
            ("market open", True, bars),
            ("market closed", False, bars),
            ("stale data", True, stale_bars),
        ):
            with self.subTest(name):
                broker = SlowBroker(fill_price="200.00")
                waits = []
                first = forward.run_forward(
                    broker, bars, forward.default_state(), sleep=waits.append
                )
                self.assertEqual(first.snapshot["trade_count"], 0)
                self.assertEqual(len(waits), forward.FILL_CHECKS - 1)
                # A repeat run while the order is open must not lose track of it.
                waiting = forward.run_forward(broker, later_bars, first.state)
                self.assertEqual(waiting.snapshot["trade_count"], 0)
                self.assertEqual(waiting.state.decisions[0]["action"], "buy")
                broker.fill()
                broker.is_open = is_open
                later = forward.run_forward(broker, later_bars, waiting.state)
                contract.validate_snapshot(later.snapshot)
                self.assertEqual(later.snapshot["trade_count"], 1)
                self.assertEqual(len(later.state.recorded_fills), 1)
                self.assertEqual(len(broker.submissions), 1)

    def test_dry_run_does_not_submit_or_mutate_state(self):
        state = forward.default_state()
        broker = FakeBroker(fill_price="200.00")
        outcome = forward.run_forward(broker, make_bars(last_close="200"), state, dry_run=True)
        self.assertIsNone(outcome.snapshot)
        self.assertIs(outcome.state, state)
        self.assertEqual(broker.submissions, [])
        self.assertTrue(any("dry-run" in line for line in outcome.lines))


class StateTests(unittest.TestCase):
    def test_state_round_trip(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "state.json"
        state = forward.default_state()
        outcome = forward.run_forward(FakeBroker(fill_price="200.00"), make_bars(last_close="200"), state)
        forward.save_state(path, outcome.state)
        loaded = forward.load_state(path)
        self.assertEqual(loaded, outcome.state)

    def test_missing_state_uses_defaults(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        loaded = forward.load_state(Path(folder.name) / "missing.json")
        self.assertEqual(loaded, forward.default_state())

    def test_state_version_mismatch_is_rejected(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "state.json"
        forward.save_state(path, forward.default_state())
        with self.assertRaisesRegex(ValueError, "belongs to"):
            forward.load_state(path, strategy_version="v2")

    def test_active_snapshot_before_start_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "before the first session"):
            forward.build_active_snapshot(forward.default_state())


class CliTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def write_csv(self, bars):
        path = self.folder / "bars.csv"
        lines = ["date,open,high,low,close,volume"]
        for bar in bars:
            lines.append(
                f"{bar.day.isoformat()},{bar.open},{bar.high},{bar.low},{bar.close},{bar.volume}"
            )
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def run_main(self, *argv, broker=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = forward.main(list(argv), client=broker)
        return code, out.getvalue(), err.getvalue()

    def test_pending_flag_writes_pending_snapshot(self):
        export = self.folder / "forward_paper.json"
        code, out, err = self.run_main("--pending", "--export", str(export))
        self.assertEqual((code, err), (0, ""))
        data = json.loads(export.read_text(encoding="utf-8"))
        contract.validate_snapshot(data)
        self.assertEqual(data["status"], "pending")
        self.assertIn("pending snapshot written", out)

    def test_execute_writes_state_and_snapshot(self):
        csv_path = self.write_csv(make_bars(last_close="200"))
        state_path = self.folder / "state.json"
        export = self.folder / "forward_paper.json"
        broker = FakeBroker(fill_price="200.00")
        argv = (
            "--csv", str(csv_path),
            "--state", str(state_path),
            "--export", str(export),
            "--strategy-version", "v1",
            "--execute",
        )
        first = self.run_main(*argv, broker=broker)
        self.assertEqual((first[0], first[2]), (0, ""))
        snapshot = json.loads(export.read_text(encoding="utf-8"))
        contract.validate_snapshot(snapshot)
        self.assertEqual(snapshot["status"], "active")
        self.assertEqual(snapshot["trade_count"], 1)
        saved = forward.load_state(state_path)
        self.assertEqual(saved.start_date, "2026-12-28")
        self.assertEqual(len(saved.decisions), 1)
        second = self.run_main(*argv, broker=broker)
        self.assertEqual((second[0], second[2]), (0, ""))
        self.assertEqual(len(broker.submissions), 1)
        repeated = json.loads(export.read_text(encoding="utf-8"))
        self.assertEqual(repeated["trade_count"], 1)

    def test_dry_run_writes_no_files(self):
        csv_path = self.write_csv(make_bars(last_close="200"))
        state_path = self.folder / "state.json"
        export = self.folder / "forward_paper.json"
        broker = FakeBroker(fill_price="200.00")
        code, out, err = self.run_main(
            "--csv", str(csv_path), "--state", str(state_path), "--export", str(export),
            "--strategy-version", "v1",
            "--dry-run", broker=broker,
        )
        self.assertEqual((code, err), (0, ""))
        self.assertIn("dry-run: no orders sent", out)
        self.assertFalse(state_path.exists())
        self.assertFalse(export.exists())
        self.assertEqual(broker.submissions, [])


if __name__ == "__main__":
    unittest.main()
