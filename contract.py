"""Shared JSON contract for dashboard snapshots (schema version 1).

One JSON file per mode. Dollar amounts are USD numbers, percentages are
percentage points (2.5 means 2.5%), dates are YYYY-MM-DD, and timestamps are
ISO 8601 UTC. Drawdown is a nonnegative magnitude. Pending scalar metrics are
null and unavailable series are empty arrays.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
MODE_HISTORICAL = "historical_backtest"
MODE_FORWARD = "forward_paper"
MODE_CRYPTO = "crypto_paper"
STATUS_PENDING = "pending"
STATUS_ACTIVE = "active"

REQUIRED_KEYS = (
    "schema_version",
    "mode",
    "status",
    "strategy_version",
    "start_date",
    "updated_at",
    "strategy_return_pct",
    "benchmark_return_pct",
    "max_drawdown_pct",
    "trade_count",
    "equity",
    "trades",
)
EQUITY_KEYS = ("date", "strategy_equity", "benchmark_equity")
TRADE_KEYS = ("date", "side", "shares", "fill_price")
SIDES = ("buy", "sell")
TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def now_utc_iso() -> str:
    return datetime.now(timezone.utc).strftime(TIMESTAMP_FORMAT)


def _money(value: Any) -> float:
    return round(float(value), 2)


def _pct(value: Any) -> float:
    return round(float(value), 4)


def _date_text(day: Any) -> str:
    if isinstance(day, date) and not isinstance(day, datetime):
        return day.isoformat()
    if isinstance(day, str):
        return day
    raise TypeError(f"expected date or ISO date text, got {type(day).__name__}")


def equity_record(day: Any, strategy_equity: Any, benchmark_equity: Any) -> dict[str, Any]:
    return {
        "date": _date_text(day),
        "strategy_equity": _money(strategy_equity),
        "benchmark_equity": _money(benchmark_equity),
    }


def trade_record(day: Any, side: str, shares: Any, fill_price: Any) -> dict[str, Any]:
    shares_value = float(shares)
    return {
        "date": _date_text(day),
        "side": str(side).lower(),
        "shares": int(shares_value) if shares_value.is_integer() else shares_value,
        "fill_price": _money(fill_price),
    }


def max_drawdown_pct(values: Sequence[float | int | Decimal]) -> Decimal:
    """Return the largest percentage decline from a prior peak as a magnitude."""
    peak: Decimal | None = None
    worst = Decimal("0")
    for raw in values:
        value = raw if isinstance(raw, Decimal) else Decimal(str(raw))
        if peak is None or value > peak:
            peak = value
        if peak is not None and peak > 0:
            drawdown = (peak - value) / peak * Decimal("100")
            if drawdown > worst:
                worst = drawdown
    return worst


def snapshot(
    *,
    mode: str,
    status: str,
    strategy_version: str,
    start_date: Any = None,
    updated_at: str | None = None,
    strategy_return_pct: Any = None,
    benchmark_return_pct: Any = None,
    max_drawdown_pct: Any = None,
    equity: Sequence[Mapping[str, Any]] = (),
    trades: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": mode,
        "status": status,
        "strategy_version": strategy_version,
        "start_date": None if start_date is None else _date_text(start_date),
        "updated_at": now_utc_iso() if updated_at is None else updated_at,
        "strategy_return_pct": None if strategy_return_pct is None else _pct(strategy_return_pct),
        "benchmark_return_pct": None if benchmark_return_pct is None else _pct(benchmark_return_pct),
        "max_drawdown_pct": None if max_drawdown_pct is None else _pct(max_drawdown_pct),
        "trade_count": len(trades),
        "equity": [dict(item) for item in equity],
        "trades": [dict(item) for item in trades],
    }


def pending_snapshot(mode: str, strategy_version: str, *, updated_at: str | None = None) -> dict[str, Any]:
    return snapshot(
        mode=mode,
        status=STATUS_PENDING,
        strategy_version=strategy_version,
        updated_at=updated_at,
    )


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_date(value: Any, label: str) -> date:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be YYYY-MM-DD text")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        parsed = None
    if parsed is None or parsed.isoformat() != value:
        raise ValueError(f"{label} must be YYYY-MM-DD, got {value!r}")
    return parsed


def _check_optional_number(value: Any, label: str, *, nonnegative: bool = False) -> None:
    if value is None:
        return
    if not _is_number(value):
        raise ValueError(f"{label} must be a number or null")
    if nonnegative and value < 0:
        raise ValueError(f"{label} must be nonnegative")


def validate_snapshot(data: Mapping[str, Any]) -> None:
    """Raise ValueError when a snapshot does not match the contract."""
    if not isinstance(data, Mapping):
        raise ValueError("snapshot must be a JSON object")
    missing = [key for key in REQUIRED_KEYS if key not in data]
    if missing:
        raise ValueError(f"missing required keys: {', '.join(missing)}")
    extra = [key for key in data if key not in REQUIRED_KEYS]
    if extra:
        raise ValueError(f"unknown keys: {', '.join(sorted(extra))}")
    if data["schema_version"] != SCHEMA_VERSION:
        raise ValueError(f"schema_version must be {SCHEMA_VERSION}")
    if data["mode"] not in (MODE_HISTORICAL, MODE_FORWARD, MODE_CRYPTO):
        raise ValueError(
            f"mode must be {MODE_HISTORICAL}, {MODE_FORWARD}, or {MODE_CRYPTO}"
        )
    if data["status"] not in (STATUS_PENDING, STATUS_ACTIVE):
        raise ValueError(f"status must be {STATUS_PENDING} or {STATUS_ACTIVE}")
    if not isinstance(data["strategy_version"], str) or not data["strategy_version"].strip():
        raise ValueError("strategy_version must be nonempty text")
    if data["start_date"] is not None:
        _check_date(data["start_date"], "start_date")
    if data["updated_at"] is not None:
        if not isinstance(data["updated_at"], str):
            raise ValueError("updated_at must be ISO 8601 UTC text or null")
        try:
            datetime.strptime(data["updated_at"], TIMESTAMP_FORMAT)
        except ValueError:
            raise ValueError("updated_at must be YYYY-MM-DDTHH:MM:SSZ or null") from None
    _check_optional_number(data["strategy_return_pct"], "strategy_return_pct")
    _check_optional_number(data["benchmark_return_pct"], "benchmark_return_pct")
    _check_optional_number(data["max_drawdown_pct"], "max_drawdown_pct", nonnegative=True)
    trade_count = data["trade_count"]
    if not isinstance(trade_count, int) or isinstance(trade_count, bool) or trade_count < 0:
        raise ValueError("trade_count must be a nonnegative integer")
    trades = data["trades"]
    if not isinstance(trades, list):
        raise ValueError("trades must be an array")
    if trade_count != len(trades):
        raise ValueError("trade_count must equal the number of trades")
    equity = data["equity"]
    if not isinstance(equity, list):
        raise ValueError("equity must be an array")
    previous_day: date | None = None
    for index, record in enumerate(equity):
        if not isinstance(record, Mapping):
            raise ValueError(f"equity[{index}] must be an object")
        if set(record.keys()) != set(EQUITY_KEYS):
            raise ValueError(f"equity[{index}] must have keys {', '.join(EQUITY_KEYS)}")
        day = _check_date(record["date"], f"equity[{index}].date")
        if previous_day is not None and day <= previous_day:
            raise ValueError("equity dates must be strictly increasing (oldest first)")
        previous_day = day
        for key in ("strategy_equity", "benchmark_equity"):
            if not _is_number(record[key]):
                raise ValueError(f"equity[{index}].{key} must be a number")
    for index, record in enumerate(trades):
        if not isinstance(record, Mapping):
            raise ValueError(f"trades[{index}] must be an object")
        keys = set(record.keys())
        if keys != set(TRADE_KEYS) and keys != set(TRADE_KEYS) | {"symbol"}:
            raise ValueError(f"trades[{index}] must have keys {', '.join(TRADE_KEYS)}")
        if "symbol" in record and (not isinstance(record["symbol"], str) or not record["symbol"].strip()):
            raise ValueError(f"trades[{index}].symbol must be nonempty text")
        _check_date(record["date"], f"trades[{index}].date")
        if record["side"] not in SIDES:
            raise ValueError(f"trades[{index}].side must be buy or sell")
        if not _is_number(record["shares"]) or record["shares"] <= 0:
            raise ValueError(f"trades[{index}].shares must be a positive number")
        if not _is_number(record["fill_price"]) or record["fill_price"] <= 0:
            raise ValueError(f"trades[{index}].fill_price must be a positive number")
    if data["status"] == STATUS_ACTIVE:
        if data["start_date"] is None:
            raise ValueError("active snapshot must have a start_date")
        for key in ("strategy_return_pct", "benchmark_return_pct", "max_drawdown_pct"):
            if data[key] is None:
                raise ValueError(f"active snapshot must have {key}")
    else:
        for key in ("strategy_return_pct", "benchmark_return_pct", "max_drawdown_pct"):
            if data[key] is not None:
                raise ValueError(f"pending snapshot must have null {key}")
        if equity or trades or trade_count != 0:
            raise ValueError("pending snapshot must have empty series and trade_count 0")


def write_snapshot(path: Path, data: Mapping[str, Any]) -> None:
    """Validate a snapshot and write it atomically as pretty JSON."""
    validate_snapshot(data)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    temp = path.with_name(path.name + ".tmp")
    with temp.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    os.replace(temp, path)
