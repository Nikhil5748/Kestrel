"""Fetch SPY daily bars from Yahoo Finance and write the project CSV format."""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

FEED_NAME = "Yahoo Finance chart API v8 (query2.finance.yahoo.com)"
HEADER = ["date", "open", "high", "low", "close", "volume"]
MIN_BARS = 51
WARMUP_BARS = 50
DEFAULT_SYMBOL = "SPY"
DEFAULT_RANGE = "5y"
DEFAULT_OUT = Path("data/spy_daily.csv")
DEFAULT_META = Path("data/spy_daily.meta.json")


class FeedError(RuntimeError):
    """The market data feed returned unusable data."""


def chart_url(symbol: str, range_: str) -> str:
    query = urllib.parse.urlencode({"range": range_, "interval": "1d", "events": "div|split"})
    return f"https://query2.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?{query}"


def fetch_json(url: str, timeout: float = 30.0) -> dict[str, Any]:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Kestrel daily bar fetch)"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise FeedError(f"cannot fetch {url}: {error}") from error


def default_cutoff(now: datetime | None = None) -> date:
    """Return the latest date whose daily bar is allowed in the file.

    During the session, today's unfinished bar stays out. After 4:05 PM New York,
    today's completed close is included so the buy-and-hold comparison can be
    marked the same day.
    """
    now = datetime.now(timezone.utc) if now is None else now
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    local = now.astimezone(ZoneInfo("America/New_York"))
    if (local.hour, local.minute) >= (16, 5):
        return local.date()
    return local.date() - timedelta(days=1)


def _format_price(value: float) -> str:
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return text or "0"


def _last_session_close(meta: Any) -> tuple[date, float] | None:
    """Return the day and closing price of the latest session in the feed summary."""
    try:
        moment = datetime.fromtimestamp(int(meta["regularMarketTime"]), tz=timezone.utc)
        return moment.date(), float(meta["regularMarketPrice"])
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None


def parse_chart(payload: dict[str, Any], *, cutoff: date) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Turn a Yahoo chart payload into canonical CSV rows plus feed metadata."""
    try:
        result = payload["chart"]["result"][0]
        timestamps = result["timestamp"]
        quote = result["indicators"]["quote"][0]
        meta = result.get("meta", {})
    except (KeyError, IndexError, TypeError) as error:
        raise FeedError(f"unexpected chart payload: {error}") from error
    series = [quote.get(key) for key in ("open", "high", "low", "close", "volume")]
    if not all(isinstance(values, list) and len(values) == len(timestamps) for values in series):
        raise FeedError("chart series are missing or not aligned")
    last_session = _last_session_close(meta)
    latest_day: date | None = None
    rows: list[dict[str, str]] = []
    for stamp, open_, high, low, close, volume in zip(timestamps, *series):
        day = datetime.fromtimestamp(int(stamp), tz=timezone.utc).date()
        if day > cutoff:
            continue
        if latest_day is None or day > latest_day:
            latest_day = day
        # The feed can leave the close out of the latest bar for hours after a session.
        if close is None and last_session is not None and last_session[0] == day:
            close = last_session[1]
        if None in (open_, high, low, close, volume):
            continue
        prices = [float(open_), float(high), float(low), float(close)]
        if any(not math.isfinite(value) or value <= 0 for value in prices):
            continue
        if not math.isfinite(float(volume)) or float(volume) < 0:
            continue
        rows.append(
            {
                "date": day.isoformat(),
                "open": _format_price(prices[0]),
                "high": _format_price(prices[1]),
                "low": _format_price(prices[2]),
                "close": _format_price(prices[3]),
                "volume": str(int(round(float(volume)))),
            }
        )
    rows.sort(key=lambda row: row["date"])
    unique: list[dict[str, str]] = []
    for row in rows:
        if unique and unique[-1]["date"] == row["date"]:
            unique[-1] = row
        else:
            unique.append(row)
    # Dropping the newest bar would pass off an older series as the latest one.
    if unique and latest_day is not None and unique[-1]["date"] != latest_day.isoformat():
        raise FeedError(f"the feed has no complete bar for {latest_day} yet; try again later")
    if len(unique) < MIN_BARS:
        raise FeedError(f"need at least {MIN_BARS} completed bars, got {len(unique)}")
    return unique, meta


def build_metadata(
    rows: list[dict[str, str]],
    *,
    symbol: str,
    range_: str,
    cutoff: date,
    feed_url: str,
    fetched_at: str,
) -> dict[str, Any]:
    last_day = rows[-1]["date"]
    return {
        "symbol": symbol,
        "feed": FEED_NAME,
        "feed_url": feed_url,
        "interval": "1d",
        "range": range_,
        "timezone": "America/New_York",
        "fetched_at": fetched_at,
        "requested_cutoff": cutoff.isoformat(),
        "completed_bar_cutoff": last_day,
        "bar_count": len(rows),
        "first_bar_date": rows[0]["date"],
        "warmup_bars": WARMUP_BARS,
        "first_evaluation_date": rows[WARMUP_BARS]["date"],
        "last_evaluation_date": last_day,
        "evaluation_bar_count": len(rows) - WARMUP_BARS,
        "strategy_version": "v1",
        "rule": "20/50-day simple moving average, long-only, signal from completed close, execute at next open",
        "costs": "zero commission, slippage, and interest",
        "dividends": "excluded; strategy and benchmark both use price-only SPY bars",
    }


def parse_adjusted(payload: dict[str, Any], rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Return date and adjusted close for each kept bar. Raise FeedError if a close is missing."""
    try:
        result = payload["chart"]["result"][0]
        timestamps = result["timestamp"]
        adjusted = result["indicators"]["adjclose"][0]["adjclose"]
    except (KeyError, IndexError, TypeError) as error:
        raise FeedError(f"adjusted closes are missing: {error}") from error
    if not isinstance(adjusted, list) or len(adjusted) != len(timestamps):
        raise FeedError("adjusted closes are missing or not aligned")
    by_day: dict[str, str] = {}
    for stamp, value in zip(timestamps, adjusted):
        if value is None:
            continue
        price = float(value)
        if not math.isfinite(price) or price <= 0:
            continue
        day = datetime.fromtimestamp(int(stamp), tz=timezone.utc).date().isoformat()
        by_day[day] = _format_price(price)
    missing = [row["date"] for row in rows if row["date"] not in by_day]
    if missing:
        raise FeedError(f"adjusted close missing for {missing[0]}")
    return [{"date": row["date"], "adjclose": by_day[row["date"]]} for row in rows]


def write_adj_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["date", "adjclose"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=HEADER, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def write_json(path: Path, data: dict[str, Any]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch SPY daily bars into the project CSV format.")
    parser.add_argument("--symbol", default=DEFAULT_SYMBOL)
    parser.add_argument("--range", dest="range_", default=DEFAULT_RANGE, help="Yahoo range (default: 5y)")
    parser.add_argument("--cutoff", metavar="YYYY-MM-DD", help="last inclusive UTC bar date")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, metavar="PATH")
    parser.add_argument("--meta", type=Path, default=DEFAULT_META, metavar="PATH")
    parser.add_argument(
        "--adj-out",
        type=Path,
        default=None,
        metavar="PATH",
        help="also write date,adjclose rows for the momentum signal",
    )
    args = parser.parse_args(argv)

    try:
        cutoff = date.fromisoformat(args.cutoff) if args.cutoff else default_cutoff()
    except ValueError:
        print("error: --cutoff must be YYYY-MM-DD", file=sys.stderr)
        return 2
    url = chart_url(args.symbol, args.range_)
    try:
        payload = fetch_json(url)
        rows, _ = parse_chart(payload, cutoff=cutoff)
        fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        metadata = build_metadata(
            rows,
            symbol=args.symbol,
            range_=args.range_,
            cutoff=cutoff,
            feed_url=url,
            fetched_at=fetched_at,
        )
        write_csv(args.out, rows)
        write_json(args.meta, metadata)
        if args.adj_out is not None:
            write_adj_csv(args.adj_out, parse_adjusted(payload, rows))
    except (FeedError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(
        f"{args.symbol}: {len(rows)} bars, {rows[0]['date']} to {rows[-1]['date']} "
        f"(cutoff {cutoff.isoformat()})"
    )
    print(f"wrote {args.out} and {args.meta}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
