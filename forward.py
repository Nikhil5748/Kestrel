"""Forward paper runner and snapshot export for the tracked Kestrel run.

The tracked run starts on the first eligible open session. On each run:

- local SPY bars hold 50 warm-up bars plus completed sessions;
- the 20/50 signal uses closes through the latest completed bar;
- an order is sent through Alpaca paper only, with a stable client order id
  so a repeated run or timeout cannot create a duplicate. A buy is a limit
  order sized so that it cannot cost more than the account's cash;
- every decision, including no-trade decisions, is written to the state file;
- the snapshot follows the shared JSON contract (mode ``forward_paper``).

When the market is closed, no order is sent. Before the run starts, export a
pending snapshot. ``--pending`` writes a pending snapshot without broker access.
``--mark-close`` updates the latest session's buy-and-hold value from that
session's close, without placing an order.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, fields
from datetime import date, datetime, timedelta
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import contract
import ket15
import paper
import trade
from strategy import KET15_VERSION, target_position

# Broker order statuses that can still turn into a fill.
WAITING_STATUSES = ("new", "accepted", "pending_new", "partially_filled")
FILL_CHECKS = 5
FILL_CHECK_DELAY = 1.0
# A buy may pay at most this far above the last close. Shares are sized at that
# price, so a buy cannot cost more than the cash in the account (no leverage).
BUY_LIMIT_BUFFER = Decimal("0.02")
CENT = Decimal("0.01")
# Decision reason for the one-off test in day_test.py.
DAY_TEST_REASON = "day_test"


@dataclass
class ForwardState:
    symbol: str = "SPY"
    strategy_version: str = "v1"
    start_date: str | None = None
    opening_equity: float | None = None
    benchmark_shares: int = 0
    benchmark_cash: float = 0.0
    benchmark_start_price: float | None = None
    last_session: str | None = None
    equity: list[dict[str, Any]] = field(default_factory=list)
    recorded_fills: dict[str, dict[str, Any]] = field(default_factory=dict)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    risk_on: bool | None = None
    rebalance_month: str | None = None


@dataclass(frozen=True)
class ForwardOutcome:
    snapshot: dict[str, Any] | None
    state: ForwardState
    lines: list[str]
    is_pending: bool = False


def default_state(symbol: str = "SPY", strategy_version: str = "v1") -> ForwardState:
    return ForwardState(symbol=symbol.upper(), strategy_version=strategy_version)


def load_state(path: Path, *, symbol: str = "SPY", strategy_version: str = "v1") -> ForwardState:
    path = Path(path)
    if not path.exists():
        return default_state(symbol, strategy_version)
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, Mapping):
        raise ValueError(f"state file {path} must hold a JSON object")
    known = {item.name for item in fields(ForwardState)}
    state = ForwardState(**{key: value for key, value in data.items() if key in known})
    if state.symbol != symbol.upper() or state.strategy_version != strategy_version:
        raise ValueError(
            f"state belongs to {state.symbol}/{state.strategy_version}, "
            f"not {symbol.upper()}/{strategy_version}"
        )
    return state


def load_live_state(path: Path, *, symbol: str = "SPY", strategy_version: str = KET15_VERSION) -> ForwardState:
    """Load the tracked state and move a v1 record onto the monthly rule."""
    path = Path(path)
    if not path.exists():
        return default_state(symbol, strategy_version)
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, Mapping):
        raise ValueError(f"state file {path} must hold a JSON object")
    known = {item.name for item in fields(ForwardState)}
    state = ForwardState(**{key: value for key, value in data.items() if key in known})
    if state.symbol != symbol.upper():
        raise ValueError(f"state belongs to {state.symbol}, not {symbol.upper()}")
    if state.strategy_version == "v1" and strategy_version == KET15_VERSION:
        state.strategy_version = KET15_VERSION
        return state
    if state.strategy_version != strategy_version:
        raise ValueError(
            f"state belongs to {state.symbol}/{state.strategy_version}, "
            f"not {symbol.upper()}/{strategy_version}"
        )
    return state


def save_state(path: Path, state: ForwardState) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "symbol": state.symbol,
        "strategy_version": state.strategy_version,
        "start_date": state.start_date,
        "opening_equity": state.opening_equity,
        "benchmark_shares": state.benchmark_shares,
        "benchmark_cash": state.benchmark_cash,
        "benchmark_start_price": state.benchmark_start_price,
        "last_session": state.last_session,
        "equity": state.equity,
        "recorded_fills": state.recorded_fills,
        "decisions": state.decisions,
        "risk_on": state.risk_on,
        "rebalance_month": state.rebalance_month,
    }
    temp = path.with_name(path.name + ".tmp")
    with temp.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")
    os.replace(temp, path)


def pending_export(strategy_version: str, *, updated_at: str | None = None) -> dict[str, Any]:
    return contract.pending_snapshot(contract.MODE_FORWARD, strategy_version, updated_at=updated_at)


def build_active_snapshot(state: ForwardState, *, updated_at: str | None = None) -> dict[str, Any]:
    if state.start_date is None or state.opening_equity is None or not state.equity:
        raise ValueError("cannot build an active snapshot before the first session is recorded")
    if state.opening_equity <= 0:
        raise ValueError("opening equity must be positive")
    opening = Decimal(str(state.opening_equity))
    latest = state.equity[-1]
    strategy_return = (Decimal(str(latest["strategy_equity"])) - opening) / opening * Decimal("100")
    benchmark_return = (Decimal(str(latest["benchmark_equity"])) - opening) / opening * Decimal("100")
    drawdown = contract.max_drawdown_pct([item["strategy_equity"] for item in state.equity])
    trades = sorted(state.recorded_fills.values(), key=lambda item: item["date"])
    return contract.snapshot(
        mode=contract.MODE_FORWARD,
        status=contract.STATUS_ACTIVE,
        strategy_version=state.strategy_version,
        start_date=state.start_date,
        updated_at=updated_at,
        strategy_return_pct=strategy_return,
        benchmark_return_pct=benchmark_return,
        max_drawdown_pct=drawdown,
        equity=list(state.equity),
        trades=trades,
    )


def _upsert_by(records: list[dict[str, Any]], key: str, value: str, record: dict[str, Any]) -> list[dict[str, Any]]:
    updated = [item for item in records if item.get(key) != value]
    updated.append(record)
    updated.sort(key=lambda item: str(item.get(key, "")))
    return updated


def _decision_record(
    session_date: date,
    signal_date: date,
    target: bool | None,
    action: str,
    shares: int,
    reason: str,
    client_order_id: str | None = None,
    limit_price: Decimal | None = None,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "session": session_date.isoformat(),
        "signal_date": signal_date.isoformat(),
        "target": target,
        "action": action,
        "shares": shares,
        "reason": reason,
    }
    if client_order_id is not None:
        record["client_order_id"] = client_order_id
    if limit_price is not None:
        record["limit_price"] = float(limit_price)
    return record


def _buy_plan(account: Mapping[str, Any], last_close: Decimal) -> tuple[int, Decimal]:
    """Return the whole shares to buy and the most to pay for each.

    Sizing at the limit price keeps the cost within cash even when the market
    opens above the last close.
    """
    limit_price = (last_close * (1 + BUY_LIMIT_BUFFER)).quantize(CENT, rounding=ROUND_DOWN)
    try:
        cash = Decimal(str(account.get("cash")))
    except (InvalidOperation, ValueError):
        return 0, limit_price
    if not cash.is_finite() or cash <= 0 or limit_price <= 0:
        return 0, limit_price
    return int(cash // limit_price), limit_price


def _session_order_id(state: ForwardState, session_date: date) -> str | None:
    """Return the client order id already placed for a session, if any."""
    for decision in state.decisions:
        if decision["session"] == session_date.isoformat():
            return decision.get("client_order_id")
    return None


def _record_late_fills(client: Any, state: ForwardState, lines: list[str]) -> bool:
    """Record fills for earlier orders that had not filled when they were placed."""
    found = False
    order_ids = [
        decision.get(key)
        for decision in state.decisions
        for key in ("client_order_id", "exit_client_order_id")
    ]
    order_ids.extend(
        order.get("client_order_id")
        for decision in state.decisions
        for order in decision.get("orders") or []
        if isinstance(order, Mapping)
    )
    for client_order_id in order_ids:
        if client_order_id is None or client_order_id in state.recorded_fills:
            continue
        try:
            order = client.get_order_by_client_order_id(client_order_id)
        except (paper.BrokerError, TimeoutError) as error:
            lines.append(f"warning: cannot check order {client_order_id}: {error}")
            continue
        fill = paper.filled_trade_record(order)
        if fill is not None:
            state.recorded_fills[client_order_id] = fill
            lines.append(
                f"recorded late fill: {fill['date']} {fill['side']} "
                f"{fill['shares']} @ {fill['fill_price']}"
            )
            found = True
    return found


def _decision_orders(decision: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    if not decision:
        return []
    orders = decision.get("orders") or []
    return [dict(order) for order in orders if isinstance(order, Mapping)]


def _submit_ket15_order(
    client: Any,
    state: ForwardState,
    session_date: date,
    order: Mapping[str, Any],
    *,
    dry_run: bool,
    sleep: Callable[[float], Any],
    lines: list[str],
) -> tuple[str, Mapping[str, Any] | None]:
    side = str(order["side"])
    symbol = str(order["symbol"])
    shares = int(order["shares"])
    client_order_id = paper.stable_client_order_id(state.strategy_version, symbol, session_date, side)
    limit = order.get("limit_price")
    limit_price = None if limit in (None, "") else Decimal(str(limit))
    payload = paper.build_order_payload(
        symbol=symbol,
        qty=shares,
        side=side,
        client_order_id=client_order_id,
        limit_price=limit_price,
    )
    result = paper.ensure_order(client, payload, dry_run=dry_run, sleep=sleep)
    lines.append(
        f"order {side} {shares} {symbol} "
        + (f"limit {limit_price} " if limit_price is not None else "")
        + f"client_order_id={client_order_id}: {result.outcome}"
    )
    refreshed = result.order
    if not dry_run and refreshed is not None and refreshed.get("id"):
        for check in range(FILL_CHECKS):
            if check:
                sleep(FILL_CHECK_DELAY)
            try:
                latest = client.get_order(str(refreshed["id"]))
            except (paper.BrokerError, TimeoutError) as error:
                lines.append(f"warning: cannot refresh order status: {error}")
                break
            if latest:
                refreshed = latest
            if refreshed.get("status") not in WAITING_STATUSES:
                break
        lines.append("  " + paper.format_order(refreshed))
    return client_order_id, refreshed


def run_ket15(
    client: Any,
    bars: Sequence[trade.Bar],
    state: ForwardState,
    *,
    dry_run: bool = False,
    calendar: Sequence[Mapping[str, Any]] | None = None,
    sleep: Callable[[float], Any] = time.sleep,
    sso_bars: Sequence[trade.Bar] | None = None,
    spy_adj: Sequence[tuple[date, float]] | None = None,
) -> ForwardOutcome:
    """Run one session of the monthly SPY/SSO rule."""
    lines: list[str] = []
    clock = client.get_clock()
    clock_now = paper.parse_timestamp(clock.get("timestamp", ""))
    market_open = bool(clock.get("is_open"))
    lines.append(f"market open: {market_open} (clock {clock_now.isoformat().replace('+00:00', 'Z')})")

    working = copy.deepcopy(state)
    has_late_fills = _record_late_fills(client, working, lines)

    if not market_open:
        if state.start_date is None:
            lines.append("market is closed and the forward run has not started: pending snapshot")
            return ForwardOutcome(pending_export(state.strategy_version), state, lines, is_pending=True)
        lines.append("market is closed: exporting the current active snapshot")
        changed = (has_late_fills or working.strategy_version != state.strategy_version) and not dry_run
        if working.strategy_version != state.strategy_version:
            changed = not dry_run
        return ForwardOutcome(build_active_snapshot(working), working if changed else state, lines)

    if sso_bars is None or spy_adj is None:
        raise ValueError("the monthly rule needs SSO bars and SPY adjusted closes")
    if len(bars) < trade.MIN_BARS or len(sso_bars) < trade.MIN_BARS:
        raise ValueError("need completed SPY and SSO bars")
    session_date = clock_now.astimezone(paper.MARKET_TZ).date()
    signal_bar = bars[-1]
    sso_bar = sso_bars[-1]
    if calendar is None:
        calendar = client.get_calendar(session_date - timedelta(days=14), session_date)
    expected = paper.latest_completed_session(calendar, clock_now)
    stale = (
        expected is None
        or signal_bar.day != expected
        or sso_bar.day != expected
        or spy_adj[-1][0] != signal_bar.day
    )
    target = None if stale else ket15.signal_from_adjusted(spy_adj, signal_bar.day)
    lines.append(f"session: {session_date}, signal date: {signal_bar.day}, target: {target}")

    if stale:
        lines.append(
            f"data freshness: STALE (SPY {signal_bar.day}, SSO {sso_bar.day}, last completed session {expected})"
        )
        if working.start_date is None:
            return ForwardOutcome(pending_export(working.strategy_version), state, lines, is_pending=True)
        decision = _decision_record(session_date, signal_bar.day, target, "no_trade", 0, "stale_data")
        working.decisions = _upsert_by(working.decisions, "session", session_date.isoformat(), decision)
        return ForwardOutcome(build_active_snapshot(working), state if dry_run else working, lines)

    positions = client.get_positions()
    account = client.get_account()
    open_orders = client.get_open_orders()
    pending = [
        order
        for order in open_orders
        if str(order.get("symbol", "")).upper() in (ket15.SPY, ket15.SSO)
    ]
    spy_shares = ket15.held_shares(positions, ket15.SPY)
    sso_shares = ket15.held_shares(positions, ket15.SSO)
    cash = ket15._cash(account)
    lines.append(f"position: {spy_shares} SPY, {sso_shares} SSO, pending orders: {len(pending)}")

    existing = next((item for item in working.decisions if item["session"] == session_date.isoformat()), None)
    month = ket15.month_key(session_date)
    monthly = working.rebalance_month != month
    risk_on = working.risk_on
    reason = "target_unchanged"
    if pending:
        reason = "pending_order"
        planned: list[dict[str, Any]] = []
    elif existing and _decision_orders(existing):
        planned = _decision_orders(existing)
        reason = str(existing.get("reason") or "resume")
        risk_on = existing.get("target")
    elif target is None:
        reason = "no_signal"
        planned = []
    else:
        if monthly:
            risk_on = target
            reason = "monthly_check"
        elif risk_on is None:
            risk_on = target
            reason = "monthly_check"
        drift = bool(risk_on) and ket15.needs_drift(spy_shares, sso_shares, signal_bar.close, sso_bar.close, cash)
        holding = spy_shares > 0 or sso_shares > 0
        mismatch = (bool(risk_on) and not holding) or ((not risk_on) and holding)
        if monthly or mismatch or drift:
            if drift and not monthly and not mismatch:
                reason = "drift"
            planned = ket15.planned_orders(
                risk_on=bool(risk_on),
                cash=cash,
                spy_shares=spy_shares,
                sso_shares=sso_shares,
                spy_close=signal_bar.close,
                sso_close=sso_bar.close,
            )
            if not planned:
                reason = "target_unchanged"
        else:
            planned = []

    placed: list[dict[str, Any]] = []
    if planned and reason != "pending_order":
        # Sells first so the buys stay inside cash.
        for order in [item for item in planned if item["side"] == "sell"] + [item for item in planned if item["side"] == "buy"]:
            if order["side"] == "buy" and not dry_run:
                account = client.get_account()
                cash = ket15._cash(account)
                limit = Decimal(str(order["limit_price"]))
                affordable = int(cash // limit) if limit > 0 else 0
                order = dict(order)
                order["shares"] = min(int(order["shares"]), affordable)
                if order["shares"] <= 0:
                    lines.append(f"skip buy {order['symbol']}: insufficient cash")
                    continue
            client_order_id, broker_order = _submit_ket15_order(
                client, working, session_date, order, dry_run=dry_run, sleep=sleep, lines=lines
            )
            saved = {
                "symbol": order["symbol"],
                "side": order["side"],
                "shares": int(order["shares"]),
                "client_order_id": client_order_id,
                "limit_price": None if order.get("limit_price") is None else float(order["limit_price"]),
            }
            placed.append(saved)
            if not dry_run and broker_order is not None:
                fill = paper.filled_trade_record(broker_order)
                if fill is not None:
                    working.recorded_fills[client_order_id] = fill
                    lines.append(
                        f"recorded fill: {fill['date']} {fill['side']} "
                        f"{fill['shares']} {fill.get('symbol', order['symbol'])} @ {fill['fill_price']}"
                    )

    action = "rebalance" if placed else "no_trade"
    if existing is None or placed or not _decision_orders(existing):
        decision = _decision_record(
            session_date,
            signal_bar.day,
            risk_on if isinstance(risk_on, bool) else target,
            action,
            sum(item["shares"] for item in placed),
            reason if placed or reason != "monthly_check" else "target_unchanged",
        )
        if placed:
            decision["orders"] = placed
            decision["reason"] = reason
        working.decisions = _upsert_by(working.decisions, "session", session_date.isoformat(), decision)

    if dry_run:
        lines.append("dry-run: no order sent and no state written")
        return ForwardOutcome(None, state, lines)

    if isinstance(risk_on, bool):
        working.risk_on = risk_on
        if monthly or working.rebalance_month is None:
            working.rebalance_month = month

    if working.start_date is None:
        opening = Decimal(str(account.get("equity")))
        price = signal_bar.close
        working.start_date = session_date.isoformat()
        working.opening_equity = float(opening)
        working.benchmark_shares = int(opening // price)
        working.benchmark_cash = round(float(opening - working.benchmark_shares * price), 2)
        working.benchmark_start_price = round(float(price), 4)

    try:
        post_account = client.get_account()
    except (paper.BrokerError, TimeoutError):
        post_account = account
    strategy_equity = Decimal(str(post_account.get("equity", account.get("equity"))))
    benchmark_equity = Decimal(str(working.benchmark_cash)) + Decimal(working.benchmark_shares) * signal_bar.close
    record = contract.equity_record(session_date, strategy_equity, benchmark_equity)
    working.equity = _upsert_by(working.equity, "date", record["date"], record)
    working.last_session = session_date.isoformat()
    snapshot = build_active_snapshot(working)
    lines.append(f"snapshot: status=active start_date={working.start_date} trades={len(working.recorded_fills)}")
    return ForwardOutcome(snapshot, working, lines)


def run_forward(
    client: Any,
    bars: Sequence[trade.Bar],
    state: ForwardState,
    *,
    dry_run: bool = False,
    calendar: Sequence[Mapping[str, Any]] | None = None,
    sleep: Callable[[float], Any] = time.sleep,
    sso_bars: Sequence[trade.Bar] | None = None,
    spy_adj: Sequence[tuple[date, float]] | None = None,
) -> ForwardOutcome:
    """Process one forward session and return a contract snapshot."""
    if state.strategy_version == KET15_VERSION:
        return run_ket15(
            client,
            bars,
            state,
            dry_run=dry_run,
            calendar=calendar,
            sleep=sleep,
            sso_bars=sso_bars,
            spy_adj=spy_adj,
        )
    lines: list[str] = []
    clock = client.get_clock()
    clock_now = paper.parse_timestamp(clock.get("timestamp", ""))
    market_open = bool(clock.get("is_open"))
    lines.append(f"market open: {market_open} (clock {clock_now.isoformat().replace('+00:00', 'Z')})")

    working = copy.deepcopy(state)
    has_late_fills = _record_late_fills(client, working, lines)

    if not market_open:
        if state.start_date is None:
            lines.append("market is closed and the forward run has not started: pending snapshot")
            return ForwardOutcome(pending_export(state.strategy_version), state, lines, is_pending=True)
        lines.append("market is closed: exporting the current active snapshot")
        changed = has_late_fills and not dry_run
        return ForwardOutcome(build_active_snapshot(working), working if changed else state, lines)

    if len(bars) < trade.MIN_BARS:
        raise ValueError(f"need at least {trade.MIN_BARS} completed bars, got {len(bars)}")
    session_date = clock_now.astimezone(paper.MARKET_TZ).date()
    if any(
        item["session"] == session_date.isoformat() and item.get("reason") == DAY_TEST_REASON
        for item in working.decisions
    ):
        # A one-day test owns this session, so the normal rule stays out of it.
        lines.append("one-day test in progress: leaving this session alone")
        changed = has_late_fills and not dry_run
        return ForwardOutcome(build_active_snapshot(working), working if changed else state, lines)
    signal_bar = bars[-1]
    closes = [float(bar.close) for bar in bars]
    target = target_position(closes)
    placed_order_id = _session_order_id(working, session_date)

    if calendar is None:
        calendar = client.get_calendar(session_date - timedelta(days=14), session_date)
    expected = paper.latest_completed_session(calendar, clock_now)
    if expected is None or signal_bar.day != expected:
        lines.append(
            f"data freshness: STALE (latest bar {signal_bar.day}, last completed session {expected})"
        )
        if working.start_date is None:
            lines.append("not starting the run on stale data: pending snapshot")
            return ForwardOutcome(pending_export(working.strategy_version), state, lines, is_pending=True)
        # Keep the decision of an order that has not filled, so a later run can find the fill.
        if placed_order_id is None or placed_order_id in working.recorded_fills:
            decision = _decision_record(
                session_date, signal_bar.day, target, "no_trade", 0, "stale_data"
            )
            working.decisions = _upsert_by(
                working.decisions, "session", session_date.isoformat(), decision
            )
        lines.append("no trade: stale data")
        return ForwardOutcome(build_active_snapshot(working), state if dry_run else working, lines)

    positions = client.get_positions()
    account = client.get_account()
    open_orders = client.get_open_orders()
    held = paper.position_shares(positions, working.symbol)
    pending_orders = [
        order for order in open_orders if str(order.get("symbol", "")).upper() == working.symbol
    ]
    lines.append(f"session: {session_date}, signal date: {signal_bar.day}, target: {target}")
    lines.append(f"position: {held} {working.symbol}, pending orders: {len(pending_orders)}")

    action = "no_trade"
    reason = "target_unchanged"
    shares = 0
    client_order_id: str | None = None
    limit_price: Decimal | None = None
    if pending_orders:
        reason = "pending_order"
    elif target is None:
        reason = "no_signal"
    elif target and held <= 0:
        shares, buy_limit = _buy_plan(account, signal_bar.close)
        if shares > 0:
            action = "buy"
            reason = "target_long"
            limit_price = buy_limit
        else:
            reason = "insufficient_cash"
    elif not target and held > 0:
        shares = int(held)
        if shares > 0:
            action = "sell"
            reason = "target_flat"
        else:
            reason = "non_whole_position"

    order: Mapping[str, Any] | None = None
    if action in ("buy", "sell"):
        client_order_id = paper.stable_client_order_id(
            working.strategy_version, working.symbol, session_date, action
        )
        payload = paper.build_order_payload(
            symbol=working.symbol,
            qty=shares,
            side=action,
            client_order_id=client_order_id,
            limit_price=limit_price,
        )
        result = paper.ensure_order(client, payload, dry_run=dry_run, sleep=sleep)
        order = result.order
        lines.append(
            f"order {action} {shares} {working.symbol} "
            + (f"limit {limit_price} " if limit_price is not None else "")
            + f"client_order_id={client_order_id}: {result.outcome}"
        )
        if not dry_run and order is not None and order.get("id"):
            # An order usually fills within seconds, so wait briefly for it.
            for check in range(FILL_CHECKS):
                if check:
                    sleep(FILL_CHECK_DELAY)
                try:
                    refreshed = client.get_order(str(order["id"]))
                except (paper.BrokerError, TimeoutError) as error:
                    lines.append(f"warning: cannot refresh order status: {error}")
                    break
                if refreshed:
                    order = refreshed
                if order.get("status") not in WAITING_STATUSES:
                    break
            lines.append("  " + paper.format_order(order))

    # A repeat run without a new order keeps the session's original order decision.
    if client_order_id is not None or placed_order_id is None:
        decision = _decision_record(
            session_date, signal_bar.day, target, action, shares, reason, client_order_id,
            limit_price,
        )
        working.decisions = _upsert_by(
            working.decisions, "session", session_date.isoformat(), decision
        )

    if dry_run:
        lines.append("dry-run: no order sent and no state written")
        return ForwardOutcome(None, state, lines)

    if order is not None and client_order_id is not None:
        fill = paper.filled_trade_record(order)
        if fill is not None:
            working.recorded_fills[client_order_id] = fill
            lines.append(
                f"recorded fill: {fill['date']} {fill['side']} "
                f"{fill['shares']} @ {fill['fill_price']}"
            )

    if working.start_date is None:
        try:
            opening = Decimal(str(account.get("equity")))
        except (InvalidOperation, ValueError):
            raise paper.BrokerError("account equity is missing or invalid") from None
        if not opening.is_finite() or opening <= 0:
            raise paper.BrokerError("account equity must be positive to start the forward run")
        price = signal_bar.close
        benchmark_shares = int(opening // price)
        benchmark_cash = opening - benchmark_shares * price
        working.start_date = session_date.isoformat()
        working.opening_equity = float(opening)
        working.benchmark_shares = benchmark_shares
        working.benchmark_cash = round(float(benchmark_cash), 2)
        working.benchmark_start_price = round(float(price), 4)
        lines.append(
            f"forward run started: date={working.start_date}, "
            f"opening_equity={working.opening_equity}, "
            f"benchmark_start_price={working.benchmark_start_price}"
        )

    try:
        post_account = client.get_account()
    except (paper.BrokerError, TimeoutError):
        post_account = account
    try:
        strategy_equity = Decimal(str(post_account.get("equity", account.get("equity"))))
    except (InvalidOperation, ValueError):
        raise paper.BrokerError("account equity is missing or invalid") from None
    benchmark_equity = (
        Decimal(str(working.benchmark_cash))
        + Decimal(working.benchmark_shares) * signal_bar.close
    )
    record = contract.equity_record(session_date, strategy_equity, benchmark_equity)
    working.equity = _upsert_by(working.equity, "date", record["date"], record)
    working.last_session = session_date.isoformat()

    snapshot = build_active_snapshot(working)
    lines.append(
        f"snapshot: status=active start_date={working.start_date} "
        f"trades={len(working.recorded_fills)}"
    )
    return ForwardOutcome(snapshot, working, lines)


def mark_close(
    client: Any,
    bars: Sequence[trade.Bar],
    state: ForwardState,
) -> ForwardOutcome:
    """Mark the latest session at its close. Places no order."""
    lines: list[str] = []
    if state.start_date is None or not state.equity or state.last_session is None:
        raise ValueError("the forward run has not started")
    clock = client.get_clock()
    if clock.get("is_open"):
        lines.append("market is still open: close mark skipped")
        return ForwardOutcome(build_active_snapshot(state), state, lines)
    session = date.fromisoformat(state.last_session)
    close_bar = next((bar for bar in bars if bar.day == session), None)
    if close_bar is None:
        raise ValueError(f"no completed close for {session.isoformat()}")
    account = client.get_account()
    try:
        strategy_equity = Decimal(str(account.get("equity")))
    except (InvalidOperation, ValueError):
        raise paper.BrokerError("account equity is missing or invalid") from None
    benchmark_equity = (
        Decimal(str(state.benchmark_cash))
        + Decimal(state.benchmark_shares) * close_bar.close
    )
    working = copy.deepcopy(state)
    record = contract.equity_record(session, strategy_equity, benchmark_equity)
    working.equity = _upsert_by(working.equity, "date", record["date"], record)
    lines.append(
        f"close mark: {session.isoformat()} strategy={record['strategy_equity']} "
        f"benchmark={record['benchmark_equity']}"
    )
    return ForwardOutcome(build_active_snapshot(working), working, lines)


def main(argv: Sequence[str] | None = None, *, client: Any = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the tracked forward paper session and export its snapshot."
    )
    parser.add_argument("--symbol", default="SPY")
    parser.add_argument("--csv", type=Path, default=Path("data/spy_daily.csv"), metavar="PATH")
    parser.add_argument("--sso-csv", type=Path, default=Path("data/sso_daily.csv"), metavar="PATH")
    parser.add_argument("--spy-adj", type=Path, default=Path("data/spy_adj.csv"), metavar="PATH")
    parser.add_argument("--state", type=Path, default=Path("data/forward_state.json"), metavar="PATH")
    parser.add_argument("--export", type=Path, default=Path("data/forward_paper.json"), metavar="PATH")
    parser.add_argument("--strategy-version", default=KET15_VERSION)
    parser.add_argument(
        "--pending",
        action="store_true",
        help="write a pending snapshot without broker access",
    )
    parser.add_argument(
        "--mark-close",
        action="store_true",
        help="after the close, update the buy-and-hold value without trading",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="preview without sending orders or writing files (default)",
    )
    mode.add_argument(
        "--execute",
        action="store_true",
        help="send paper orders and write state and export",
    )
    args = parser.parse_args(argv)
    dry_run = not args.execute

    if args.pending:
        snapshot = pending_export(args.strategy_version)
        try:
            contract.write_snapshot(args.export, snapshot)
        except (OSError, ValueError) as error:
            print(f"error: cannot write {args.export}: {error}", file=sys.stderr)
            return 1
        print(f"pending snapshot written to {args.export}")
        return 0

    try:
        state = load_live_state(args.state, symbol=args.symbol, strategy_version=args.strategy_version)
        bars = trade.load_bars(args.csv)
        sso_bars = trade.load_bars(args.sso_csv) if args.strategy_version == KET15_VERSION and not args.mark_close else None
        spy_adj = ket15.load_adjusted(args.spy_adj) if args.strategy_version == KET15_VERSION and not args.mark_close else None
    except OSError as error:
        print(f"error: cannot read price data: {error.strerror or error}", file=sys.stderr)
        return 1
    except (trade.CsvError, ValueError, json.JSONDecodeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    try:
        broker = client if client is not None else paper.build_client()
        if args.mark_close:
            if dry_run:
                print("dry-run: close mark not written")
                return 0
            outcome = mark_close(broker, bars, state)
        else:
            outcome = run_forward(
                broker,
                bars,
                state,
                dry_run=dry_run,
                sso_bars=sso_bars,
                spy_adj=spy_adj,
            )
    except (paper.BrokerError, TimeoutError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    for line in outcome.lines:
        print(line)
    if dry_run:
        print("dry-run: no orders sent and no files written")
        return 0
    if args.mark_close and outcome.state is state:
        return 0
    try:
        if outcome.snapshot is not None:
            contract.write_snapshot(args.export, outcome.snapshot)
            print(
                f"snapshot written to {args.export} "
                f"(status={outcome.snapshot['status']}, start_date={outcome.snapshot['start_date']})"
            )
        if outcome.state is not state:
            save_state(args.state, outcome.state)
            print(f"state written to {args.state}")
    except (OSError, ValueError) as error:
        print(f"error: cannot write output: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
