"""One-off test for 2026-12-30: buy SPY now and sell just before the close.

The normal v1 rule is skipped for this one session only. Paper orders only.
Alpaca's paper closing-auction orders can expire part filled, so the exit is a
market order shortly before the close.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

import contract
import forward
import paper
import trade

TEST_DAY = date(2026, 12, 30)
EXIT_BEFORE_CLOSE = timedelta(minutes=2)
REFRESH_SECONDS = 600
FILL_CHECKS = 40


def order_id(state: forward.ForwardState, side: str) -> str:
    return paper.stable_client_order_id(state.strategy_version, state.symbol, TEST_DAY, side)


def wait_for_fill(client: Any, order: Any, sleep: Callable[[float], Any]) -> dict[str, Any] | None:
    for _ in range(FILL_CHECKS):
        fill = paper.filled_trade_record(order)
        if fill is not None and order.get("status") == "filled":
            return fill
        if order.get("status") in (*paper.FINISHED_STATUSES, "rejected"):
            break
        sleep(1.5)
        try:
            order = client.get_order(str(order["id"])) or order
        except (paper.BrokerError, TimeoutError) as error:
            print(f"warning: cannot refresh order: {error}")
    raise paper.BrokerError(f"order did not fill: {paper.format_order(order)}")


def find_decision(state: forward.ForwardState) -> dict[str, Any]:
    for decision in state.decisions:
        if decision["session"] == TEST_DAY.isoformat():
            return decision
    raise ValueError("the normal run has not recorded this session yet")


def record_equity(client: Any, state: forward.ForwardState) -> None:
    equity = Decimal(str(client.get_account().get("equity")))
    day = TEST_DAY.isoformat()
    current = next(item for item in state.equity if item["date"] == day)
    record = contract.equity_record(day, equity, current["benchmark_equity"])
    state.equity = forward._upsert_by(state.equity, "date", day, record)
    print(f"account value: {record['strategy_equity']}", flush=True)


def enter(client: Any, state: forward.ForwardState, last_close: Decimal,
          sleep: Callable[[float], Any] = time.sleep,
          publish: Callable[[], Any] = lambda: None) -> Any:
    """Buy once and return the time to sell."""
    clock = client.get_clock()
    now = paper.parse_timestamp(clock.get("timestamp", ""))
    if not clock.get("is_open") or now.astimezone(paper.MARKET_TZ).date() != TEST_DAY:
        raise ValueError(f"this test only runs while the market is open on {TEST_DAY}")
    exit_at = paper.parse_timestamp(clock.get("next_close", "")) - EXIT_BEFORE_CLOSE
    buy_id = order_id(state, "buy")
    decision = find_decision(state)
    order = client.get_order_by_client_order_id(buy_id)
    if order is None:
        if now >= exit_at - timedelta(minutes=5):
            raise ValueError("too close to the market close to start the test")
        if paper.position_shares(client.get_positions(), state.symbol) or client.get_open_orders():
            raise ValueError("the account must hold only cash, with no open orders")
        shares, limit_price = forward._buy_plan(client.get_account(), last_close)
        if shares <= 0:
            raise ValueError("not enough cash to buy one share")
        payload = paper.build_order_payload(
            symbol=state.symbol, qty=shares, side="buy",
            client_order_id=buy_id, limit_price=limit_price,
        )
        order = paper.ensure_order(client, payload, sleep=sleep).order
    decision.update(
        action="buy",
        shares=int(Decimal(str(order["qty"]))),
        reason=forward.DAY_TEST_REASON,
        client_order_id=buy_id,
        exit_client_order_id=order_id(state, "sell"),
    )
    if order.get("limit_price"):
        decision["limit_price"] = float(order["limit_price"])
    try:
        state.recorded_fills[buy_id] = wait_for_fill(client, order, sleep)
    except paper.BrokerError:
        publish()  # Keep track of the order so a later run can find its fill.
        raise
    print(f"bought: {state.recorded_fills[buy_id]}", flush=True)
    record_equity(client, state)
    return exit_at


def leave(client: Any, state: forward.ForwardState,
          sleep: Callable[[float], Any] = time.sleep) -> None:
    sell_id = order_id(state, "sell")
    order = client.get_order_by_client_order_id(sell_id)
    if order is None:
        shares = int(state.recorded_fills[order_id(state, "buy")]["shares"])
        payload = paper.build_order_payload(
            symbol=state.symbol, qty=shares, side="sell", client_order_id=sell_id
        )
        order = paper.ensure_order(client, payload, sleep=sleep).order
    state.recorded_fills[sell_id] = wait_for_fill(client, order, sleep)
    print(f"sold: {state.recorded_fills[sell_id]}", flush=True)
    record_equity(client, state)


def seconds_left(client: Any, exit_at: Any) -> float:
    now = paper.parse_timestamp(client.get_clock().get("timestamp", ""))
    return (exit_at - now).total_seconds()


def hold(client: Any, state: forward.ForwardState, exit_at: Any, publish: Callable[[], Any],
         sleep: Callable[[float], Any] = time.sleep) -> None:
    """Refresh the account value while holding, then sell."""
    remaining = seconds_left(client, exit_at)
    while remaining > 0:
        step = min(REFRESH_SECONDS, remaining)
        sleep(step)
        remaining -= step
        if remaining <= 0:
            break
        try:
            remaining = seconds_left(client, exit_at)
            record_equity(client, state)
            publish()
        except Exception as error:  # A missed refresh must never stop the sale.
            print(f"warning: refresh failed: {error}", flush=True)
    for attempt in range(5):
        try:
            leave(client, state, sleep)
            return
        except (paper.BrokerError, TimeoutError) as error:
            print(f"warning: sale attempt {attempt + 1} failed: {error}", flush=True)
            if attempt == 4:
                raise
            sleep(5)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--export", type=Path, required=True)
    parser.add_argument("--publish", help="shell command that publishes the files")
    args = parser.parse_args(argv)

    client = paper.build_client()
    state = forward.load_state(args.state)
    last_close = trade.load_bars(args.csv)[-1].close

    def publish() -> None:
        forward.save_state(args.state, state)
        contract.write_snapshot(args.export, forward.build_active_snapshot(state))
        if args.publish:
            subprocess.run(args.publish, shell=True, check=True)

    exit_at = enter(client, state, last_close, publish=publish)
    try:
        publish()
    except subprocess.CalledProcessError as error:
        print(f"warning: publish failed: {error}", flush=True)
    hold(client, state, exit_at, publish)
    for attempt in range(5):
        try:
            publish()
            return 0
        except subprocess.CalledProcessError:
            if attempt == 4:
                raise
            time.sleep(10)
    return 0


if __name__ == "__main__":
    sys.exit(main())
