"""Tests for the weekly results entry formatter."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import contract  # noqa: E402
import weekly  # noqa: E402


class WeeklyEntryTests(unittest.TestCase):
    def test_active_entry_uses_latest_equity_date(self):
        snapshot = contract.snapshot(
            mode=contract.MODE_HISTORICAL,
            status=contract.STATUS_ACTIVE,
            strategy_version="v1",
            start_date="2024-01-02",
            updated_at="2024-01-05T21:00:00Z",
            strategy_return_pct=1.5,
            benchmark_return_pct=2.25,
            max_drawdown_pct=3.0,
            equity=[
                contract.equity_record("2024-01-02", 10000, 10000),
                contract.equity_record("2024-01-03", 10150, 10225),
            ],
            trades=[contract.trade_record("2024-01-02", "buy", 5, 100)],
        )
        entry = weekly.weekly_entry(snapshot)
        self.assertIn("- Latest session covered: 2024-01-03", entry)
        self.assertIn("- Strategy return: 1.50%", entry)
        self.assertIn("- Benchmark return: 2.25%", entry)
        self.assertIn("- Max drawdown: 3.00%", entry)
        self.assertIn("- Number of fills: 1", entry)

    def test_pending_entry_uses_not_available(self):
        entry = weekly.weekly_entry(contract.pending_snapshot(contract.MODE_FORWARD, "v1"))
        self.assertIn("- Latest session covered: n/a", entry)
        self.assertIn("- Strategy return: n/a", entry)
        self.assertIn("- Number of fills: 0", entry)

    def test_cli_reads_snapshot_and_rejects_invalid(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "snap.json"
        path.write_text(json.dumps(contract.pending_snapshot(contract.MODE_FORWARD, "v1")), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = weekly.main(["--snapshot", str(path)])
        self.assertEqual(code, 0)
        self.assertIn("Mode:", out.getvalue())

        bad = Path(folder.name) / "bad.json"
        bad.write_text("{}", encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = weekly.main(["--snapshot", str(bad)])
        self.assertEqual(code, 1)
        self.assertIn("missing required keys", err.getvalue())


if __name__ == "__main__":
    unittest.main()
