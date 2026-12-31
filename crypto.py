"""Paper-only Bitcoin runner for the Crypto ventures account.

Credentials come from the environment:

  ALPACA_CRYPTO_API_KEY_ID
  ALPACA_CRYPTO_API_SECRET_KEY

The SPY paper keys are not used. Orders go only to the Alpaca paper endpoint.
This module never prints credential values.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import contract
import paper
from crypto_strategy import DEFAULT_MODE, LOOKBACK_BARS, STRATEGY_VERSION, rule_for, target_position

SYMBOL = "BTC/USD"
POSITION_SYMBOLS = {"BTCUSD", "BTC/USD", "BTC"}
KEY_ENV = "ALPACA_CRYPTO_API_KEY_ID"
SECRET_ENV = "ALPACA_CRYPTO_API_SECRET_KEY"
CASH_BUFFER = Decimal("0.98")
MIN_NOTIONAL = Decimal("1")
BTC_STEP = Decimal("0.0001")
FILL_CHECKS = 5
FILL_CHECK_DELAY = 2
CHART_URL = (
    "https://query2.finance.yahoo.com/v8/finance/chart/BTC-USD?interval=1h&range=3mo"
)
CHART_URL_5M = (
    "https://query2.finance.yahoo.com/v8/finance/chart/BTC-USD?interval=5m&range=1d"
)
MODE_PATH = Path("docs/data/crypto_mode.json")


@dataclass
class CryptoState:
    strategy_version: str = STRATEGY_VERSION
    start_date: str | None = None
    opening_equity: float | None = None
    benchmark_qty: float = 0.0
    benchmark_cash: float = 0.0
    last_session: str | None = None
    last_slot: str | None = None
    equity: list[dict[str, Any]] = field(default_factory=list)
    recorded_fills: dict[str, dict[str, Any]] = field(default_factory=dict)
    decisions: list[dict[str, Any]] = field(default_factory=list)


def pending_snapshot() -> dict[str, Any]:
    return contract.pending_snapshot(contract.MODE_CRYPTO, STRATEGY_VERSION)


def load_state(path: Path) -> CryptoState:
    if not path.exists():
        return CryptoState()
    raw = json.loads(path.read_text(encoding="utf-8"))
    return CryptoState(
        strategy_version=raw.get("strategy_version", STRATEGY_VERSION),
        start_date=raw.get("start_date"),
        opening_equity=raw.get("opening_equity"),
        benchmark_qty=float(raw.get("benchmark_qty") or 0),
        benchmark_cash=float(raw.get("benchmark_cash") or 0),
        last_session=raw.get("last_session"),
        last_slot=raw.get("last_slot"),
        equity=list(raw.get("equity") or []),
        recorded_fills=dict(raw.get("recorded_fills") or {}),
        decisions=list(raw.get("decisions") or []),
    )


def save_state(path: Path, state: CryptoState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state.__dict__, indent=2) + "\n", encoding="utf-8")


def build_snapshot(state: CryptoState) -> dict[str, Any]:
    if state.start_date is None or state.opening_equity is None or not state.equity:
        return pending_snapshot()
    opening = Decimal(str(state.opening_equity))
    latest = state.equity[-1]
    strategy_return = (Decimal(str(latest["strategy_equity"])) - opening) / opening * Decimal("100")
    benchmark_return = (Decimal(str(latest["benchmark_equity"])) - opening) / opening * Decimal("100")
    drawdown = contract.max_drawdown_pct([item["strategy_equity"] for item in state.equity])
    trades = sorted(state.recorded_fills.values(), key=lambda item: (item["date"], item["side"]))
    return contract.snapshot(
        mode=contract.MODE_CRYPTO,
        status=contract.STATUS_ACTIVE,
        strategy_version=state.strategy_version,
        start_date=state.start_date,
        strategy_return_pct=strategy_return,
        benchmark_return_pct=benchmark_return,
        max_drawdown_pct=drawdown,
        equity=list(state.equity),
        trades=trades,
    )


def crypto_client() -> paper.AlpacaPaperClient:
    key = os.environ.get(KEY_ENV, "").strip()
    secret = os.environ.get(SECRET_ENV, "").strip()
    if not key or not secret:
        raise paper.BrokerError(f"missing crypto paper credentials: set {KEY_ENV} and {SECRET_ENV}")
    return paper.AlpacaPaperClient(key, secret)


def load_mode(path: Path = MODE_PATH) -> str:
    """Return the saved Crypto rule. Unknown or missing files use btc3."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return DEFAULT_MODE
    mode = str(raw.get("mode", DEFAULT_MODE))
    return mode if mode in {"btc3", "aggressive"} else DEFAULT_MODE


def save_mode(mode: str, path: Path = MODE_PATH, now: datetime | None = None) -> str:
    """Save btc3 or aggressive. Return the mode that was saved."""
    chosen = mode if mode in {"btc3", "aggressive"} else DEFAULT_MODE
    moment = datetime.now(timezone.utc) if now is None else now
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"mode": chosen, "updated_at": moment.strftime("%Y-%m-%dT%H:%M:%SZ")}, indent=2) + "\n",
        encoding="utf-8",
    )
    return chosen


def fetch_closes(now: datetime | None = None, mode: str = DEFAULT_MODE) -> list[tuple[date, Decimal]]:
    """Return completed closes for the active rule, oldest first."""
    if rule_for(mode)["bars"] == "5m":
        return fetch_five_minute_closes(now)
    return fetch_daily_closes(now)


def fetch_five_minute_closes(now: datetime | None = None) -> list[tuple[date, Decimal]]:
    """Return completed BTC-USD 5-minute closes, oldest first. The unfinished bar is dropped."""
    now = datetime.now(timezone.utc) if now is None else now
    request = urllib.request.Request(CHART_URL_5M, headers={"User-Agent": "Mozilla/5.0 (Kestrel crypto)"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
        result = payload["chart"]["result"][0]
        stamps = result["timestamp"]
        closes = result["indicators"]["quote"][0]["close"]
    except (urllib.error.URLError, TimeoutError, OSError, KeyError, IndexError, TypeError, json.JSONDecodeError) as error:
        raise paper.BrokerError(f"cannot read Bitcoin prices: {error}") from error
    cutoff = now.timestamp() - 5 * 60
    bars: list[tuple[int, date, Decimal]] = []
    for stamp, close in zip(stamps, closes):
        if close is None or int(stamp) > cutoff:
            continue
        day = datetime.fromtimestamp(int(stamp), tz=timezone.utc).date()
        price = Decimal(str(close))
        if price > 0:
            bars.append((int(stamp), day, price))
    bars.sort(key=lambda item: item[0])
    ordered = [(day, price) for _, day, price in bars]
    if len(ordered) <= int(rule_for("aggressive")["lookback"]):
        raise paper.BrokerError("not enough completed Bitcoin closes to decide")
    return ordered


def fetch_daily_closes(now: datetime | None = None) -> list[tuple[date, Decimal]]:
    """Return completed BTC-USD daily closes, oldest first. Today is dropped.

    Yahoo's daily candle can be missing, so each day's close is the last completed
    hourly close on that UTC date.
    """
    now = datetime.now(timezone.utc) if now is None else now
    request = urllib.request.Request(CHART_URL, headers={"User-Agent": "Mozilla/5.0 (Kestrel crypto)"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
        result = payload["chart"]["result"][0]
        stamps = result["timestamp"]
        closes = result["indicators"]["quote"][0]["close"]
    except (urllib.error.URLError, TimeoutError, OSError, KeyError, IndexError, TypeError, json.JSONDecodeError) as error:
        raise paper.BrokerError(f"cannot read Bitcoin prices: {error}") from error
    today = now.date()
    by_day: dict[date, tuple[int, Decimal]] = {}
    for stamp, close in zip(stamps, closes):
        if close is None:
            continue
        moment = datetime.fromtimestamp(int(stamp), tz=timezone.utc)
        day = moment.date()
        if day >= today:
            continue
        price = Decimal(str(close))
        previous = by_day.get(day)
        if price > 0 and (previous is None or int(stamp) >= previous[0]):
            by_day[day] = (int(stamp), price)
    ordered = [(day, price) for day, (_, price) in sorted(by_day.items())]
    if len(ordered) <= LOOKBACK_BARS:
        raise paper.BrokerError("not enough completed Bitcoin closes to decide")
    return ordered


def slot_id(now: datetime | None = None) -> str:
    moment = datetime.now(timezone.utc) if now is None else now
    minute = moment.minute - (moment.minute % 5)
    return moment.replace(minute=minute, second=0, microsecond=0).strftime("%Y-%m-%dT%H%M")


def position_qty(positions: list[dict[str, Any]]) -> Decimal:
    total = Decimal("0")
    for position in positions:
        symbol = str(position.get("symbol", "")).upper().replace("/", "")
        if symbol not in {"BTCUSD", "BTC"}:
            continue
        try:
            total += Decimal(str(position.get("qty", "0")))
        except (InvalidOperation, ValueError):
            continue
    return total


def floor_qty(qty: Decimal) -> Decimal:
    return (qty / BTC_STEP).to_integral_value(rounding=ROUND_DOWN) * BTC_STEP


def buy_notional(account: dict[str, Any]) -> Decimal | None:
    cash = Decimal(str(account.get("cash", "0")))
    notional = (cash * CASH_BUFFER).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    return notional if notional >= MIN_NOTIONAL else None


def execute_order(
    client: Any,
    state: CryptoState,
    *,
    version: str,
    session: date,
    slot: str | None,
    action: str,
    qty: Decimal,
    sleep: Callable[[float], Any],
    lines: list[str],
) -> str | None:
    """Submit one paper order if needed and record a confirmed fill. Return the client order id."""
    order_id = paper.stable_client_order_id(version, "BTCUSD", slot or session.isoformat(), action)
    existing = client.get_order_by_client_order_id(order_id)
    if existing is None:
        payload = {
            "symbol": SYMBOL,
            "side": action,
            "type": "market",
            "time_in_force": "gtc",
            "client_order_id": order_id,
        }
        if action == "buy":
            payload["notional"] = str(qty)
        else:
            payload["qty"] = str(qty)
        client.submit_order(payload)
        lines.append(f"submitted {action} {qty}")
    else:
        lines.append(f"reused {action} order")
    filled = client.get_order_by_client_order_id(order_id)
    for check in range(FILL_CHECKS):
        if filled and filled.get("status") in paper.FINISHED_STATUSES:
            break
        if check:
            sleep(FILL_CHECK_DELAY)
        filled = client.get_order_by_client_order_id(order_id)
    record = paper.filled_trade_record(filled or {})
    if record is not None:
        state.recorded_fills[order_id] = record
        lines.append(f"filled {record['side']} {record['shares']} @ {record['fill_price']}")
    return order_id


def run_crypto(
    client: Any,
    closes: list[tuple[date, Decimal]],
    state: CryptoState,
    *,
    session: date,
    sleep: Callable[[float], Any] = time.sleep,
    slot: str | None = None,
    mode: str = DEFAULT_MODE,
) -> tuple[dict[str, Any], CryptoState, list[str]]:
    lines: list[str] = []
    settings = rule_for(mode)
    version = str(settings["version"])
    prices = [float(price) for _, price in closes]
    signal_day, signal_close = closes[-1]
    target = target_position(prices, int(settings["lookback"]))
    held = position_qty(client.get_positions())
    account = client.get_account()
    lines.append(f"session {session.isoformat()} signal {signal_day.isoformat()} target {target} held {held}")

    order_id = None
    action = "no_trade"
    reason = "target_unchanged"
    qty = Decimal("0")
    planned: list[str] = []
    holding = held >= BTC_STEP
    aggressive = mode == "aggressive"
    if target is None:
        reason = "no_signal"
    elif aggressive and target:
        reason = "target_long"
        if holding:
            planned = ["sell", "buy"]
        else:
            planned = ["buy"]
    elif aggressive and not target:
        reason = "target_flat"
        if holding:
            planned = ["sell"]
        else:
            planned = ["buy", "sell"]
    elif target and not holding:
        notional = buy_notional(account)
        if notional is not None:
            planned = ["buy"]
            reason = "target_long"
        else:
            reason = "insufficient_cash"
    elif not target and holding:
        planned = ["sell"]
        reason = "target_flat"

    for step in planned:
        account = client.get_account()
        held = position_qty(client.get_positions())
        if step == "buy":
            notional = buy_notional(account)
            if notional is None:
                reason = "insufficient_cash"
                break
            qty = notional
            action = "buy"
        else:
            sell_qty = floor_qty(held)
            if sell_qty < BTC_STEP:
                break
            qty = sell_qty
            action = "sell"
        order_id = execute_order(
            client,
            state,
            version=version,
            session=session,
            slot=slot,
            action=action,
            qty=qty,
            sleep=sleep,
            lines=lines,
        )

    state.decisions = [item for item in state.decisions if item.get("session") != session.isoformat()]
    state.decisions.append(
        {
            "session": session.isoformat(),
            "signal_date": signal_day.isoformat(),
            "target": target,
            "action": action,
            "shares": 0.0 if action == "buy" else float(qty),
            "notional": float(qty) if action == "buy" else None,
            "reason": reason,
            "client_order_id": order_id,
        }
    )
    state.decisions.sort(key=lambda item: item["session"])

    equity = Decimal(str(client.get_account().get("equity")))
    if state.start_date is None:
        state.start_date = session.isoformat()
        state.opening_equity = float(equity)
        price = signal_close
        opening = equity
        state.benchmark_qty = float(opening / price)
        state.benchmark_cash = 0.0
        lines.append(f"crypto run started equity={state.opening_equity}")
    benchmark = Decimal(str(state.benchmark_cash)) + Decimal(str(state.benchmark_qty)) * signal_close
    record = contract.equity_record(session, equity, benchmark)
    state.equity = [item for item in state.equity if item["date"] != session.isoformat()]
    state.equity.append(record)
    state.equity.sort(key=lambda item: item["date"])
    state.strategy_version = version
    state.last_session = session.isoformat()
    if slot:
        state.last_slot = slot
    return build_snapshot(state), state, lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the Bitcoin paper session.")
    parser.add_argument("--state", type=Path, default=Path("run/crypto_state.json"))
    parser.add_argument("--export", type=Path, default=Path("docs/data/crypto_paper.json"))
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args(argv)
    if not args.execute:
        print("dry-run: no crypto order sent")
        return 0
    if not os.environ.get(KEY_ENV, "").strip() or not os.environ.get(SECRET_ENV, "").strip():
        print("crypto paper keys are not set yet; no order sent")
        return 0
    try:
        state = load_state(args.state)
        requested = os.environ.get("CRYPTO_MODE", "").strip()
        # The dashboard saves the rule before the check starts. Follow that file.
        if requested in {"btc3", "aggressive"} and not MODE_PATH.is_file():
            mode = save_mode(requested)
        else:
            mode = load_mode()
        version = str(rule_for(mode)["version"])
        now = datetime.now(timezone.utc)
        slot = slot_id(now)
        if state.last_slot == slot and state.strategy_version == version:
            snapshot = build_snapshot(state)
            contract.write_snapshot(args.export, snapshot)
            record = Path("docs/data/crypto_record.json")
            record.parent.mkdir(parents=True, exist_ok=True)
            record.write_text(args.state.read_text(encoding="utf-8"), encoding="utf-8")
            print("crypto slot already recorded")
            return 0
        closes = fetch_closes(now, mode)
        session = now.date()
        snapshot, state, lines = run_crypto(
            crypto_client(), closes, state, session=session, slot=slot, mode=mode
        )
        lines.insert(0, f"mode {mode}")
        for line in lines:
            print(line)
        save_state(args.state, state)
        contract.write_snapshot(args.export, snapshot)
        record = Path("docs/data/crypto_record.json")
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(args.state.read_text(encoding="utf-8"), encoding="utf-8")
    except (paper.BrokerError, TimeoutError, ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
