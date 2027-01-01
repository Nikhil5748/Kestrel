"""Tests for the app.py dashboard launcher."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app  # noqa: E402
import contract  # noqa: E402

PENDING_FORWARD = contract.pending_snapshot(contract.MODE_FORWARD, "v1")
PENDING_BACKTEST = contract.pending_snapshot(contract.MODE_HISTORICAL, "v1")


class ServerTests(unittest.TestCase):
    def start(self):
        server = app.make_server()
        self.addCleanup(server.server_close)
        return server

    def test_serves_the_dashboard_and_nothing_outside_docs(self):
        server = self.start()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        for path in ("/", "/app.js", "/styles.css", "/data/historical_backtest.json"):
            with self.subTest(path), urllib.request.urlopen(base + path, timeout=5) as reply:
                self.assertEqual(reply.status, 200)
                self.assertTrue(reply.read())
        for path in ("/trade.py", "/../trade.py", "/%2e%2e/trade.py"):
            with self.subTest(path), self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(base + path, timeout=5)
            caught.exception.close()
            self.assertEqual(caught.exception.code, 404)

    def test_uses_another_port_when_one_is_taken(self):
        self.assertNotEqual(self.start().server_port, self.start().server_port)

    def test_sp500_quote_is_market_data_not_a_bot_result(self):
        quote = {
            "name": "S&P 500",
            "symbol": "^GSPC",
            "price": 7393.4,
            "previous_close": 7418.97,
            "change": -25.57,
            "change_pct": -0.34,
            "as_of": "2026-12-29T21:36:57Z",
            "points": [{"time": "2026-12-29T14:30:00Z", "price": 7414.19}],
        }
        server = self.start()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        with mock.patch.object(app, "sp500_quote", return_value=quote):
            with urllib.request.urlopen(
                f"http://127.0.0.1:{server.server_port}/api/sp500", timeout=5
            ) as reply:
                self.assertEqual(reply.status, 200)
                self.assertEqual(json.loads(reply.read().decode("utf-8")), quote)

    def test_live_account_omits_broker_ids(self):
        payload = {
            "equity": 10012.34,
            "cash": 540.12,
            "shares": 13,
            "price": 728.55,
            "as_of": "2026-12-30T20:16:00Z",
        }
        server = self.start()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        with mock.patch.object(app, "live_account", return_value=payload):
            with urllib.request.urlopen(
                f"http://127.0.0.1:{server.server_port}/api/account", timeout=5
            ) as reply:
                body = json.loads(reply.read().decode("utf-8"))
        self.assertEqual(body, payload)
        self.assertNotIn("id", body)
        self.assertNotIn("account_number", body)

    def test_live_account_failure_is_reported(self):
        server = self.start()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        with mock.patch.object(app, "live_account", side_effect=app.AccountError("not configured")):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(
                    f"http://127.0.0.1:{server.server_port}/api/account", timeout=5
                )
            self.assertEqual(caught.exception.code, 502)
            caught.exception.close()

    def test_btc_quote_is_market_data_not_a_bot_result(self):
        quote = {
            "name": "Bitcoin",
            "symbol": "BTC-USD",
            "price": 48033.0,
            "previous_close": 47500.0,
            "change": 533.0,
            "change_pct": 1.12,
            "as_of": "2026-12-30T05:00:00Z",
            "points": [{"time": "2026-12-30T04:00:00Z", "price": 47900.0}],
        }
        server = self.start()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        with mock.patch.object(app, "btc_quote", return_value=quote):
            with urllib.request.urlopen(
                f"http://127.0.0.1:{server.server_port}/api/btc", timeout=5
            ) as reply:
                self.assertEqual(reply.status, 200)
                self.assertEqual(json.loads(reply.read().decode("utf-8")), quote)

    def test_sp500_quote_failure_is_reported(self):
        server = self.start()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        with mock.patch.object(app, "sp500_quote", side_effect=app.QuoteError("feed down")):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(
                    f"http://127.0.0.1:{server.server_port}/api/sp500", timeout=5
                )
            self.assertEqual(caught.exception.code, 502)
            caught.exception.close()


class QuoteParseTests(unittest.TestCase):
    def test_parse_sp500_reads_price_change_and_points(self):
        payload = {
            "chart": {
                "result": [
                    {
                        "meta": {
                            "regularMarketPrice": 7393.4,
                            "previousClose": 7418.97,
                            "regularMarketTime": 1798580217,
                        },
                        "timestamp": [1798551000, 1798551300],
                        "indicators": {"quote": [{"close": [7414.19, None]}]},
                    }
                ]
            }
        }
        quote = app.parse_sp500(payload)
        self.assertEqual(quote["price"], 7393.4)
        self.assertEqual(quote["previous_close"], 7418.97)
        self.assertEqual(quote["change"], -25.57)
        self.assertEqual(quote["change_pct"], -0.34)
        self.assertEqual(quote["points"], [{"time": "2026-12-29T13:30:00Z", "price": 7414.19}])

    def test_parse_live_account_keeps_only_display_fields(self):
        account = {
            "id": "secret-account",
            "account_number": "PA123",
            "equity": "10012.344",
            "cash": "540.1",
        }
        positions = [
            {"symbol": "QQQ", "qty": "2", "current_price": "400"},
            {"symbol": "SPY", "qty": "13", "current_price": "728.554"},
        ]
        reading = app.parse_live_account(
            account, positions, as_of=datetime(2026, 12, 30, 20, 16, tzinfo=timezone.utc)
        )
        self.assertEqual(
            reading,
            {
                "equity": 10012.34,
                "cash": 540.1,
                "shares": 13,
                "sso_shares": 0,
                "price": 728.55,
                "sso_price": None,
                "as_of": "2026-12-30T20:16:00Z",
            },
        )
        self.assertNotIn("secret-account", json.dumps(reading))
        self.assertNotIn("PA123", json.dumps(reading))

    def test_parse_crypto_account_keeps_fractional_bitcoin(self):
        account = {
            "id": "secret-account",
            "account_number": "PA999",
            "equity": "10040.5",
            "cash": "200.25",
        }
        positions = [{"symbol": "BTCUSD", "qty": "0.196", "current_price": "50100.126"}]
        reading = app.parse_crypto_account(
            account, positions, as_of=datetime(2026, 12, 30, 0, 20, tzinfo=timezone.utc)
        )
        self.assertEqual(reading["shares"], 0.196)
        self.assertEqual(reading["price"], 50100.13)
        self.assertEqual(reading["fills"], [])
        self.assertNotIn("secret-account", json.dumps(reading))
        self.assertNotIn("PA999", json.dumps(reading))

    def test_parse_crypto_fills_keep_only_display_fields(self):
        fills = app.parse_crypto_fills(
            [
                {
                    "id": "secret-order",
                    "symbol": "BTC/USD",
                    "side": "buy",
                    "filled_qty": "0.1876",
                    "filled_avg_price": "51217.844",
                    "filled_at": "2026-12-31T06:17:00Z",
                },
                {
                    "id": "other",
                    "symbol": "ETH/USD",
                    "side": "buy",
                    "filled_qty": "1",
                    "filled_avg_price": "3000",
                    "filled_at": "2026-12-31T06:17:00Z",
                },
            ]
        )
        self.assertEqual(
            fills,
            [{"date": "2026-12-31", "side": "buy", "shares": 0.1876, "fill_price": 51217.84}],
        )
        self.assertNotIn("secret-order", json.dumps(fills))


class PublishTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name) / "data"
        self.target = Path(folder.name) / "docs"
        self.source.mkdir()

    def save(self, name, data):
        (self.source / name).write_text(json.dumps(data), encoding="utf-8")

    def test_copies_each_snapshot_that_exists(self):
        self.save("forward_paper.json", PENDING_FORWARD)
        names = app.publish_snapshots(self.source, self.target)
        self.assertEqual(names, ["forward_paper.json"])
        copied = json.loads((self.target / "forward_paper.json").read_text(encoding="utf-8"))
        self.assertEqual(copied, PENDING_FORWARD)

    def test_older_results_do_not_replace_newer_ones(self):
        def backtest(*days):
            return contract.snapshot(
                mode=contract.MODE_HISTORICAL,
                status=contract.STATUS_ACTIVE,
                strategy_version="v1",
                start_date=days[0],
                strategy_return_pct=0,
                benchmark_return_pct=0,
                max_drawdown_pct=0,
                equity=[contract.equity_record(day, 10000, 10000) for day in days],
            )

        name = "historical_backtest.json"
        for days, published in (
            (("2026-12-24", "2026-12-28"), [name]),
            (("2026-12-24",), []),
            (("2026-12-24", "2026-12-28", "2026-12-29"), [name]),
        ):
            with self.subTest(days), contextlib.redirect_stdout(io.StringIO()):
                self.save(name, backtest(*days))
                self.assertEqual(app.publish_snapshots(self.source, self.target), published)
        self.assertEqual(app.last_day(self.target / name), "2026-12-29")

    def test_one_bad_snapshot_changes_nothing(self):
        self.save("historical_backtest.json", PENDING_BACKTEST)
        cases = {
            "account data": {**PENDING_FORWARD, "account_id": "secret"},
            "wrong mode": PENDING_BACKTEST,
        }
        for name, data in cases.items():
            with self.subTest(name):
                self.save("forward_paper.json", data)
                with self.assertRaises(ValueError):
                    app.publish_snapshots(self.source, self.target)
                self.assertFalse(self.target.exists())


class MainTests(unittest.TestCase):
    def test_failed_update_does_not_open_the_dashboard(self):
        err = io.StringIO()
        with (
            mock.patch("fetch_spy.main", return_value=1),
            mock.patch.object(app, "make_server") as make_server,
            contextlib.redirect_stderr(err),
        ):
            self.assertEqual(app.main(["--update"]), 1)
        make_server.assert_not_called()
        self.assertIn("keeps its earlier results", err.getvalue())


if __name__ == "__main__":
    unittest.main()
