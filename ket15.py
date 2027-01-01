"""Forward paper execution for the monthly 12-month momentum rule."""

from __future__ import annotations

import csv
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import paper
import trade
from strategy import DRIFT_LIMIT, MOMENTUM_LOOKBACK, momentum_target

SPY = "SPY"
SSO = "SSO"
BUY_LIMIT_BUFFER = Decimal("0.02")
CENT = Decimal("0.01")


def load_adjusted(path: Path) -> list[tuple[date, float]]:
    rows: list[tuple[date, float]] = []
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != ["date", "adjclose"]:
            raise ValueError(f"{path} must have header date,adjclose")
        for row in reader:
            day = date.fromisoformat(row["date"])
            price = float(row["adjclose"])
            if rows and day <= rows[-1][0]:
                raise ValueError(f"{path} dates must be strictly increasing")
            if price <= 0:
                raise ValueError(f"{path} has a nonpositive adjusted close")
            rows.append((day, price))
    if len(rows) < MOMENTUM_LOOKBACK + 1:
        raise ValueError(f"{path} needs at least {MOMENTUM_LOOKBACK + 1} adjusted closes")
    return rows


def month_key(session: date) -> str:
    return session.isoformat()[:7]


def limit_price(close: Decimal) -> Decimal:
    return (close * (1 + BUY_LIMIT_BUFFER)).quantize(CENT, rounding=ROUND_DOWN)


def _cash(account: Mapping[str, Any]) -> Decimal:
    try:
        cash = Decimal(str(account.get("cash")))
    except (InvalidOperation, ValueError):
        return Decimal("0")
    if not cash.is_finite() or cash < 0:
        return Decimal("0")
    return cash


def target_shares(equity: Decimal, price: Decimal) -> int:
    if equity <= 0 or price <= 0:
        return 0
    return int((equity / 2) // price)


def needs_drift(spy_shares: int, sso_shares: int, spy_close: Decimal, sso_close: Decimal, cash: Decimal) -> bool:
    equity = cash + Decimal(spy_shares) * spy_close + Decimal(sso_shares) * sso_close
    if equity <= 0 or (spy_shares <= 0 and sso_shares <= 0):
        return False
    weight = (Decimal(spy_shares) * spy_close) / equity
    return abs(weight - Decimal("0.5")) > Decimal(str(DRIFT_LIMIT))


def planned_orders(
    *,
    risk_on: bool,
    cash: Decimal,
    spy_shares: int,
    sso_shares: int,
    spy_close: Decimal,
    sso_close: Decimal,
) -> list[dict[str, Any]]:
    """Return sells first, then buys, using whole shares and no borrowing."""
    orders: list[dict[str, Any]] = []
    if not risk_on:
        if spy_shares > 0:
            orders.append({"symbol": SPY, "side": "sell", "shares": spy_shares, "limit_price": None})
        if sso_shares > 0:
            orders.append({"symbol": SSO, "side": "sell", "shares": sso_shares, "limit_price": None})
        return orders

    equity = cash + Decimal(spy_shares) * spy_close + Decimal(sso_shares) * sso_close
    spy_limit = limit_price(spy_close)
    sso_limit = limit_price(sso_close)
    want_spy = target_shares(equity, spy_limit)
    want_sso = target_shares(equity, sso_limit)
    if spy_shares > want_spy:
        orders.append({"symbol": SPY, "side": "sell", "shares": spy_shares - want_spy, "limit_price": None})
    if sso_shares > want_sso:
        orders.append({"symbol": SSO, "side": "sell", "shares": sso_shares - want_sso, "limit_price": None})
    if want_spy > spy_shares:
        orders.append({"symbol": SPY, "side": "buy", "shares": want_spy - spy_shares, "limit_price": spy_limit})
    if want_sso > sso_shares:
        orders.append({"symbol": SSO, "side": "buy", "shares": want_sso - sso_shares, "limit_price": sso_limit})
    return orders


def held_shares(positions: Sequence[Mapping[str, Any]], symbol: str) -> int:
    qty = paper.position_shares(positions, symbol)
    if qty <= 0:
        return 0
    return int(qty)


def signal_from_adjusted(adjusted: Sequence[tuple[date, float]], signal_day: date) -> bool | None:
    closes = [price for day, price in adjusted if day <= signal_day]
    if not closes or adjusted[-1][0] != signal_day:
        return None
    return momentum_target(closes)
