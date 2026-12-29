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
