"""CLI and simulated order accounting for the Kestrel trading bot prototype."""

from __future__ import annotations

import argparse
import csv
import math
import sys
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable, Sequence

import contract

HEADER = ["date", "open", "high", "low", "close", "volume"]
WARMUP_BARS = 50
MIN_BARS = WARMUP_BARS + 1
STARTING_CASH = Decimal("10000")

Signal = Callable[[Sequence[float]], "bool | None"]


class CsvError(ValueError):
    """The input CSV does not match the documented format."""


@dataclass(frozen=True)
class Bar:
    day: date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int


@dataclass(frozen=True)
class Fill:
    day: date
    side: str
    shares: int
    price: Decimal
    cash_after: Decimal


@dataclass(frozen=True)
class EquityPoint:
    day: date
    strategy_equity: Decimal
    benchmark_equity: Decimal


@dataclass(frozen=True)
class Result:
    fills: list[Fill]
    starting_cash: Decimal
    cash: Decimal
    shares: int
    ending_equity: Decimal
    benchmark_shares: int
    benchmark_equity: Decimal
    equity: list[EquityPoint]

    @property
    def pnl(self) -> Decimal:
        return self.ending_equity - self.starting_cash

    @property
    def return_pct(self) -> Decimal:
        return self.pnl / self.starting_cash * 100

    @property
    def benchmark_return_pct(self) -> Decimal:
        return (self.benchmark_equity - self.starting_cash) / self.starting_cash * 100


def _parse_date(text: str, line: int) -> date:
    try:
        day = date.fromisoformat(text)
    except ValueError:
        day = None
    # Newer Python versions accept other ISO forms, so check the round trip.
    if day is None or day.isoformat() != text:
        raise CsvError(f"line {line}: date must be YYYY-MM-DD, got {text!r}")
    return day


def _parse_price(name: str, text: str, line: int) -> Decimal:
    try:
        price = Decimal(text)
    except InvalidOperation:
        price = None
    # The signal receives floats, so the value must also be usable as a float.
    if (
        price is None
        or not price.is_finite()
        or not math.isfinite(float(price))
        or float(price) <= 0
    ):
        raise CsvError(
            f"line {line}: {name} must be a positive finite number, got {text!r}"
        )
    return price


def _parse_volume(text: str, line: int) -> int:
    if not (text.isascii() and text.isdigit()):
        raise CsvError(
            f"line {line}: volume must be a nonnegative integer, got {text!r}"
        )
    return int(text)


def load_bars(path: Path) -> list[Bar]:
    """Read and validate daily bars. Raise CsvError if the format is wrong."""
    bars: list[Bar] = []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.reader(handle)
        if next(reader, None) != HEADER:
            raise CsvError(f"line 1: header must be {','.join(HEADER)}")
        for row in reader:
            if not row:
                continue
            line = reader.line_num
            if len(row) != len(HEADER):
                raise CsvError(
                    f"line {line}: expected {len(HEADER)} columns, got {len(row)}"
                )
            day = _parse_date(row[0], line)
            if bars and day <= bars[-1].day:
                raise CsvError(
                    f"line {line}: dates must be strictly increasing, "
                    f"got {day} after {bars[-1].day}"
                )
            prices = [
                _parse_price(name, text, line)
                for name, text in zip(HEADER[1:5], row[1:5])
            ]
            bars.append(Bar(day, *prices, _parse_volume(row[5], line)))
    if len(bars) < MIN_BARS:
        raise CsvError(f"need at least {MIN_BARS} rows, got {len(bars)}")
    return bars


def replay(
    bars: Sequence[Bar], signal: Signal, starting_cash: Decimal = STARTING_CASH
) -> Result:
    """Simulate the signal over the bars, filling orders at each bar's open.

    The first bar that can trade is row 51. The signal for each bar only sees
    closes through the previous bar.
    """
    if len(bars) < MIN_BARS:
        raise ValueError(f"need at least {MIN_BARS} bars, got {len(bars)}")

    closes = [float(bar.close) for bar in bars]
    cash = starting_cash
    shares = 0
    last_target: bool | None = None
    fills: list[Fill] = []
    equity: list[EquityPoint] = []

    benchmark_open = bars[WARMUP_BARS].open
    benchmark_shares = int(starting_cash // benchmark_open)
    benchmark_cash = starting_cash - benchmark_shares * benchmark_open

    for index in range(WARMUP_BARS, len(bars)):
        target = signal(closes[:index])
        if target is not None and target != last_target:
            last_target = target
            bar = bars[index]
            if target:
                quantity = int(cash // bar.open)
                if quantity:
                    cash -= quantity * bar.open
                    shares = quantity
                    fills.append(Fill(bar.day, "BUY", quantity, bar.open, cash))
            elif shares:
                cash += shares * bar.open
                fills.append(Fill(bar.day, "SELL", shares, bar.open, cash))
                shares = 0
        bar = bars[index]
        equity.append(
            EquityPoint(
                bar.day,
                cash + shares * bar.close,
                benchmark_cash + benchmark_shares * bar.close,
            )
        )

    final_close = bars[-1].close
    return Result(
        fills=fills,
        starting_cash=starting_cash,
        cash=cash,
        shares=shares,
        ending_equity=cash + shares * final_close,
        benchmark_shares=benchmark_shares,
        benchmark_equity=benchmark_cash + benchmark_shares * final_close,
        equity=equity,
    )


def build_export(
    bars: Sequence[Bar],
    result: Result,
    *,
    strategy_version: str = "v1",
    updated_at: str | None = None,
) -> dict[str, Any]:
    """Build the historical backtest snapshot that follows the JSON contract."""
    equity_records = [
        contract.equity_record(point.day, point.strategy_equity, point.benchmark_equity)
        for point in result.equity
    ]
    trades = [
        contract.trade_record(fill.day, fill.side.lower(), fill.shares, fill.price)
        for fill in result.fills
    ]
    drawdown = contract.max_drawdown_pct([point.strategy_equity for point in result.equity])
    return contract.snapshot(
        mode=contract.MODE_HISTORICAL,
        status=contract.STATUS_ACTIVE,
        strategy_version=strategy_version,
        start_date=bars[WARMUP_BARS].day.isoformat(),
        updated_at=updated_at,
        strategy_return_pct=result.return_pct,
        benchmark_return_pct=result.benchmark_return_pct,
        max_drawdown_pct=drawdown,
        equity=equity_records,
        trades=trades,
    )


def _money(value: Decimal) -> str:
    text = f"${abs(value):,.2f}"
    return f"-{text}" if round(value, 2) < 0 else text


def _percent(value: Decimal) -> str:
    text = f"{abs(value):,.2f}%"
    return f"-{text}" if round(value, 2) < 0 else text


def format_report(bars: Sequence[Bar], result: Result) -> str:
    lines = [
        f"Simulated replay: {bars[WARMUP_BARS].day} to {bars[-1].day} "
        f"({len(bars) - WARMUP_BARS} bars after {WARMUP_BARS} warm-up bars)",
        "",
        "Fills",
    ]
    for fill in result.fills:
        lines.append(
            f"  {fill.day}  {fill.side:<4}  {fill.shares:,} shares "
            f"@ {_money(fill.price)}  cash {_money(fill.cash_after)}"
        )
    if not result.fills:
        lines.append("  none")
    lines += [
        "",
        "Summary",
        f"  Trades (fills):    {len(result.fills)}",
        f"  Starting cash:     {_money(result.starting_cash)}",
        f"  Ending cash:       {_money(result.cash)}",
        f"  Shares held:       {result.shares:,}",
        f"  Ending equity:     {_money(result.ending_equity)}",
        f"  P&L:               {_money(result.pnl)}",
        f"  Return:            {_percent(result.return_pct)}",
        f"  Benchmark equity:  {_money(result.benchmark_equity)}",
        f"  Benchmark return:  {_percent(result.benchmark_return_pct)}",
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Replay the Kestrel strategy over daily bars with simulated cash."
    )
    parser.add_argument(
        "--csv",
        required=True,
        type=Path,
        metavar="PATH",
        help=f"daily bars with the header {','.join(HEADER)}",
    )
    parser.add_argument(
        "--export",
        type=Path,
        metavar="PATH",
        help="write the backtest snapshot to PATH as JSON",
    )
    parser.add_argument(
        "--strategy-version",
        default="v1",
        metavar="VERSION",
        help="strategy version label (default: v1)",
    )
    args = parser.parse_args(argv)

    try:
        bars = load_bars(args.csv)
    except OSError as error:
        print(f"error: cannot read {args.csv}: {error.strerror}", file=sys.stderr)
        return 1
    except (CsvError, csv.Error, UnicodeDecodeError) as error:
        print(f"error: {args.csv}: {error}", file=sys.stderr)
        return 1

    from strategy import target_position

    result = replay(bars, target_position)
    if args.export is not None:
        snapshot = build_export(bars, result, strategy_version=args.strategy_version)
        try:
            contract.write_snapshot(args.export, snapshot)
        except OSError as error:
            print(
                f"error: cannot write {args.export}: {error.strerror or error}",
                file=sys.stderr,
            )
            return 1
        except ValueError as error:
            print(f"error: invalid snapshot: {error}", file=sys.stderr)
            return 1

    print(format_report(bars, result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
