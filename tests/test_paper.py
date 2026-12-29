"""Tests for the Alpaca paper-only client, idempotency, and CLI checks."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import paper  # noqa: E402

CALENDAR = [
    {"date": "2026-12-24", "open": "09:30", "close": "13:00"},
    {"date": "2026-12-28", "open": "09:30", "close": "16:00"},
]


def response(status, payload):
    return status, json.dumps(payload).encode("utf-8")


class FakeTransport:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append({"method": method, "url": url, "headers": dict(headers), "body": body})
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def make_client(*results):
    transport = FakeTransport(*results)
    client = paper.AlpacaPaperClient("key-id", "secret-value", transport=transport)
    return client, transport


class ClientTests(unittest.TestCase):
    def test_only_paper_endpoint_is_allowed(self):
        with self.assertRaisesRegex(ValueError, "paper endpoint"):
            paper.AlpacaPaperClient("key", "secret", base_url="https://api.alpaca.markets")

    def test_get_clock_sends_headers_and_parses_json(self):
        client, transport = make_client(response(200, {"is_open": True, "timestamp": "2026-12-28T15:00:00Z"}))
        clock = client.get_clock()
        self.assertTrue(clock["is_open"])
        call = transport.calls[0]
        self.assertEqual(call["method"], "GET")
        self.assertEqual(call["url"], "https://paper-api.alpaca.markets/v2/clock")
        self.assertEqual(call["headers"]["APCA-API-KEY-ID"], "key-id")
        self.assertEqual(call["headers"]["APCA-API-SECRET-KEY"], "secret-value")

    def test_lookup_by_client_order_id_returns_none_on_404(self):
        client, transport = make_client(response(404, {"message": "not found"}))
        self.assertIsNone(client.get_order_by_client_order_id("cid-1"))
        self.assertIn("orders:by_client_order_id", transport.calls[0]["url"])
        self.assertIn("client_order_id=cid-1", transport.calls[0]["url"])

    def test_error_message_does_not_leak_credentials(self):
        client, _ = make_client(response(500, {"message": "boom"}))
        with self.assertRaises(paper.BrokerError) as caught:
            client.get_account()
        self.assertIn("HTTP 500", str(caught.exception))
        self.assertNotIn("key-id", str(caught.exception))
        self.assertNotIn("secret-value", str(caught.exception))

    def test_load_credentials_reads_environment_names(self):
        key, secret = paper.load_credentials({"ALPACA_API_KEY_ID": " a ", "ALPACA_API_SECRET_KEY": " b "})
        self.assertEqual((key, secret), ("a", "b"))
        with self.assertRaisesRegex(paper.BrokerError, "ALPACA_API_KEY_ID"):
            paper.load_credentials({})


class OrderIdTests(unittest.TestCase):
    def test_stable_id_is_deterministic_and_safe(self):
        first = paper.stable_client_order_id("v1", "spy", date(2026, 12, 28), "buy")
        second = paper.stable_client_order_id("v1", "spy", date(2026, 12, 28), "buy")
        self.assertEqual(first, second)
        self.assertEqual(first, "kestrel-v1-SPY-2026-12-28-buy")
        self.assertLessEqual(len(first), paper.MAX_CLIENT_ORDER_ID)
        self.assertNotEqual(first, paper.stable_client_order_id("v1", "SPY", date(2026, 12, 28), "sell"))

    def test_long_version_and_bad_side_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "longer than"):
            paper.stable_client_order_id("v" * 60, "SPY", date(2026, 12, 28), "buy")
        with self.assertRaisesRegex(ValueError, "side"):
            paper.stable_client_order_id("v1", "SPY", date(2026, 12, 28), "hold")

    def test_payload_validation(self):
        payload = paper.build_order_payload(
            symbol="spy", qty=5, side="buy", client_order_id="cid"
        )
        self.assertEqual(
            payload,
            {
                "symbol": "SPY",
                "qty": "5",
                "side": "buy",
                "type": "market",
                "time_in_force": "day",
                "client_order_id": "cid",
            },
        )
        for bad_qty in (0, -1, 1.5, True):
            with self.subTest(bad_qty=bad_qty):
                with self.assertRaises(ValueError):
                    paper.build_order_payload(symbol="SPY", qty=bad_qty, side="buy", client_order_id="cid")

    def test_limit_price_makes_a_limit_order(self):
        payload = paper.build_order_payload(
            symbol="SPY", qty=5, side="buy", client_order_id="cid", limit_price=Decimal("204.00")
        )
        self.assertEqual(payload["type"], "limit")
        self.assertEqual(payload["limit_price"], "204.00")
        self.assertEqual(payload["time_in_force"], "day")
        for bad_price in (Decimal("0"), Decimal("-1"), Decimal("NaN"), 204.0, "204.00"):
            with self.subTest(bad_price=bad_price):
                with self.assertRaisesRegex(ValueError, "limit_price"):
                    paper.build_order_payload(
                        symbol="SPY", qty=5, side="buy", client_order_id="cid", limit_price=bad_price
                    )


class FakeOrderClient:
    def __init__(self, *, existing=None, submit_results=()):
        self.existing = dict(existing or {})
        self.lookup_results = []
        self.submit_results = list(submit_results)
        self.submits = []
        self.lookups = []

    def get_order_by_client_order_id(self, cid):
        self.lookups.append(cid)
        if self.lookup_results:
            result = self.lookup_results.pop(0)
            if isinstance(result, Exception):
                raise result
            return result
        return self.existing.get(cid)

    def submit_order(self, payload):
        self.submits.append(dict(payload))
        result = self.submit_results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class EnsureOrderTests(unittest.TestCase):
    def payload(self):
        return paper.build_order_payload(symbol="SPY", qty=3, side="buy", client_order_id="cid-1")

    def test_dry_run_plans_without_submitting(self):
        client = FakeOrderClient()
        result = paper.ensure_order(client, self.payload(), dry_run=True)
        self.assertEqual(result.outcome, "planned")
        self.assertEqual(client.submits, [])

    def test_existing_order_is_reused(self):
        existing = {"id": "o1", "client_order_id": "cid-1", "status": "filled"}
        client = FakeOrderClient(existing={"cid-1": existing})
        result = paper.ensure_order(client, self.payload())
        self.assertEqual(result.outcome, "existing")
        self.assertEqual(result.order, existing)
        self.assertEqual(client.submits, [])

    def test_submit_success(self):
        order = {"id": "o1", "client_order_id": "cid-1", "status": "accepted"}
        client = FakeOrderClient(submit_results=[order])
        result = paper.ensure_order(client, self.payload())
        self.assertEqual(result.outcome, "submitted")
        self.assertEqual(result.order, order)
        self.assertEqual(len(client.submits), 1)

    def test_timeout_then_lookup_finds_existing_order(self):
        order = {"id": "o1", "client_order_id": "cid-1", "status": "filled"}
        client = FakeOrderClient()
        client.lookup_results = [None, order]
        client.submit_results = [TimeoutError("slow")]
        slept = []
        result = paper.ensure_order(client, self.payload(), retry_delay=2.0, sleep=slept.append)
        self.assertEqual(result.outcome, "existing")
        self.assertEqual(client.submits, [self.payload()])
        self.assertEqual(slept, [2.0])
        self.assertEqual(len(client.lookups), 2)

    def test_timeout_then_lookup_missing_retries_once(self):
        order = {"id": "o1", "client_order_id": "cid-1", "status": "accepted"}
        client = FakeOrderClient()
        client.lookup_results = [None, None]
        client.submit_results = [TimeoutError("slow"), order]
        result = paper.ensure_order(client, self.payload(), retry_delay=0.0)
        self.assertEqual(result.outcome, "submitted")
        self.assertEqual(len(client.submits), 2)

    def test_repeated_timeouts_raise_and_look_up_finally(self):
        client = FakeOrderClient()
        client.lookup_results = [None, None, None]
        client.submit_results = [TimeoutError("slow"), TimeoutError("slow")]
        with self.assertRaisesRegex(paper.BrokerError, "timed out after 2 attempts"):
            paper.ensure_order(client, self.payload(), retry_delay=0.0)
        self.assertEqual(len(client.submits), 2)
        self.assertEqual(len(client.lookups), 3)

    def test_lookup_timeout_blocks_submission(self):
        client = FakeOrderClient()
        client.lookup_results = [TimeoutError("lookup slow")]
        with self.assertRaises(TimeoutError):
            paper.ensure_order(client, self.payload())
        self.assertEqual(client.submits, [])


class CalendarAndFillTests(unittest.TestCase):
    def test_latest_completed_session_before_and_after_close(self):
        before_close = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)
        after_close = datetime(2026, 12, 28, 22, 0, tzinfo=timezone.utc)
        self.assertEqual(paper.latest_completed_session(CALENDAR, before_close), date(2026, 12, 24))
        self.assertEqual(paper.latest_completed_session(CALENDAR, after_close), date(2026, 12, 28))

    def test_freshness_requires_exact_latest_completed_match(self):
        now = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)
        self.assertEqual(paper.check_data_freshness(date(2026, 12, 24), CALENDAR, now), (True, date(2026, 12, 24)))
        self.assertEqual(paper.check_data_freshness(date(2026, 12, 23), CALENDAR, now), (False, date(2026, 12, 24)))
        self.assertEqual(paper.check_data_freshness(None, CALENDAR, now), (False, date(2026, 12, 24)))

    def test_parse_timestamp_accepts_z_and_offset(self):
        self.assertEqual(
            paper.parse_timestamp("2026-12-28T10:00:00-05:00"),
            datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(
            paper.parse_timestamp("2026-12-28T15:00:00Z"),
            datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc),
        )

    def test_filled_trade_record(self):
        order = {
            "status": "filled",
            "side": "buy",
            "filled_qty": "5",
            "filled_avg_price": "100.126",
            "filled_at": "2026-12-28T15:01:00Z",
        }
        self.assertEqual(
            paper.filled_trade_record(order),
            {"date": "2026-12-28", "side": "buy", "shares": 5, "fill_price": 100.13},
        )
        self.assertIsNone(paper.filled_trade_record({**order, "status": "accepted"}))
        self.assertIsNone(paper.filled_trade_record({**order, "status": "partially_filled"}))
        # An order that ended part filled records the shares that filled.
        expired = {**order, "status": "expired", "filled_at": None, "updated_at": "2026-12-28T21:00:00Z"}
        self.assertEqual(
            paper.filled_trade_record(expired),
            {"date": "2026-12-28", "side": "buy", "shares": 5, "fill_price": 100.13},
        )
        unfilled = {**expired, "filled_qty": "0", "filled_avg_price": None}
        self.assertIsNone(paper.filled_trade_record(unfilled))
        self.assertIsNone(paper.filled_trade_record({**order, "filled_avg_price": None}))

    def test_position_shares_sums_symbol(self):
        positions = [
            {"symbol": "SPY", "qty": "5"},
            {"symbol": "AAPL", "qty": "10"},
            {"symbol": "spy", "qty": "2"},
        ]
        self.assertEqual(paper.position_shares(positions, "SPY"), Decimal("7"))


class FakeBroker:
    def __init__(self, *, is_open=True, positions=None, open_orders=None):
        self.is_open = is_open
        self.positions = positions or []
        self.open_orders = open_orders or []
        self.orders = {}
        self.submissions = []

    def get_clock(self):
        return {"is_open": self.is_open, "timestamp": "2026-12-28T15:00:00Z"}

    def get_account(self):
        return {"equity": "10000.00", "cash": "10000.00", "account_number": "SECRET"}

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
            "filled_avg_price": "100.00",
            "filled_at": "2026-12-28T15:01:00Z",
        }
        self.orders[payload["client_order_id"]] = order
        return order

    def get_order(self, order_id):
        for order in self.orders.values():
            if order["id"] == order_id:
                return order
        return None


class CliTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def run_main(self, *argv, broker=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = paper.main(list(argv), client=broker)
        return code, out.getvalue(), err.getvalue()

    def write_csv(self, end=date(2026, 12, 24), count=51):
        start = end - timedelta(days=count - 1)
        lines = ["date,open,high,low,close,volume"]
        for offset in range(count):
            day = start + timedelta(days=offset)
            lines.append(f"{day.isoformat()},100,101,99,100,1000")
        path = self.folder / "bars.csv"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def test_missing_credentials_mentions_env_names_only(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            code, out, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("ALPACA_API_KEY_ID", err)
        self.assertIn("ALPACA_API_SECRET_KEY", err)
        self.assertEqual(out, "")

    def test_dry_run_checks_account_without_submitting(self):
        broker = FakeBroker()
        code, out, err = self.run_main(
            "--side", "buy", "--qty", "5", "--csv", str(self.write_csv()), broker=broker
        )
        self.assertEqual((code, err), (0, ""))
        self.assertIn("market open:        True", out)
        self.assertIn("data freshness:     fresh", out)
        self.assertIn("dry-run: would submit paper buy SPY qty 5", out)
        self.assertIn("client_order_id=kestrel-v1-SPY-2026-12-28-buy", out)
        self.assertNotIn("SECRET", out)
        self.assertEqual(broker.submissions, [])

    def test_execute_submits_once_then_reuses_order(self):
        broker = FakeBroker()
        csv_path = self.write_csv()
        first = self.run_main("--side", "buy", "--qty", "5", "--csv", str(csv_path), "--execute", broker=broker)
        self.assertEqual((first[0], first[2]), (0, ""))
        self.assertIn("submitted paper order", first[1])
        self.assertIn("fill: 2026-12-28 buy 5 @ 100.0", first[1])
        second = self.run_main("--side", "buy", "--qty", "5", "--csv", str(csv_path), "--execute", broker=broker)
        self.assertEqual((second[0], second[2]), (0, ""))
        self.assertIn("existing paper order", second[1])
        self.assertEqual(len(broker.submissions), 1)

    def test_execute_refuses_stale_csv_without_override(self):
        broker = FakeBroker()
        stale = self.write_csv(end=date(2026, 12, 23))
        code, out, err = self.run_main(
            "--side", "buy", "--qty", "5", "--csv", str(stale), "--execute", broker=broker
        )
        self.assertEqual(code, 1)
        self.assertIn("STALE", out)
        self.assertIn("stale", err)
        self.assertEqual(broker.submissions, [])


if __name__ == "__main__":
    unittest.main()
