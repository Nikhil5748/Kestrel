"""Build a weekly results markdown entry from a snapshot JSON file."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import contract


def _fmt_pct(value: Any) -> str:
    return "n/a" if value is None else f"{value:.2f}%"


def weekly_entry(snapshot: dict[str, Any], *, latest_session: str | None = None) -> str:
    contract.validate_snapshot(snapshot)
    if latest_session is None:
        if snapshot["equity"]:
            latest_session = snapshot["equity"][-1]["date"]
        else:
            latest_session = "n/a"
    lines = [
        f"- Mode: `{snapshot['mode']}` ({snapshot['status']})",
        f"- Strategy version: `{snapshot['strategy_version']}`",
        f"- Latest session covered: {latest_session}",
        f"- Strategy return: {_fmt_pct(snapshot['strategy_return_pct'])}",
        f"- Benchmark return: {_fmt_pct(snapshot['benchmark_return_pct'])}",
        f"- Max drawdown: {_fmt_pct(snapshot['max_drawdown_pct'])}",
        f"- Number of fills: {snapshot['trade_count']}",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print a weekly results entry from a snapshot.")
    parser.add_argument("--snapshot", type=Path, required=True, metavar="PATH")
    parser.add_argument("--latest-session", metavar="YYYY-MM-DD")
    args = parser.parse_args(argv)
    try:
        with args.snapshot.open(encoding="utf-8") as handle:
            snapshot = json.load(handle)
        print(weekly_entry(snapshot, latest_session=args.latest_session))
    except OSError as error:
        print(f"error: cannot read {args.snapshot}: {error.strerror or error}", file=sys.stderr)
        return 1
    except (json.JSONDecodeError, ValueError) as error:
        print(f"error: {args.snapshot}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
