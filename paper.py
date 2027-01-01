"""Alpaca paper-only checks and idempotent order placement for Kestrel.

Credentials come from the environment:

  ALPACA_API_KEY_ID
  ALPACA_API_SECRET_KEY

Only the Alpaca paper endpoint is allowed. Nothing in this module prints or
writes the credential values.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import trade

PAPER_BASE_URL = "https://paper-api.alpaca.markets"
API_KEY_ENV = "ALPACA_API_KEY_ID"
API_SECRET_ENV = "ALPACA_API_SECRET_KEY"
MARKET_TZ = ZoneInfo("America/New_York")
MAX_CLIENT_ORDER_ID = 48
# Broker order statuses after which an order cannot fill any further.
FINISHED_STATUSES = ("filled", "canceled", "expired")
Transport = Callable[[str, str, Mapping[str, str], bytes | None, float], tuple[int, bytes]]


class BrokerError(RuntimeError):
    """The broker request failed or returned an error."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def build_client() -> "AlpacaPaperClient":
    key_id, secret_key = load_credentials()
    return AlpacaPaperClient(key_id, secret_key)


def load_credentials(environ: Mapping[str, str] | None = None) -> tuple[str, str]:
    env = os.environ if environ is None else environ
    key_id = env.get(API_KEY_ENV, "").strip()
    secret = env.get(API_SECRET_ENV, "").strip()
    if not key_id or not secret:
        raise BrokerError(
            f"missing broker credentials: set {API_KEY_ENV} and {API_SECRET_ENV} in the environment"
        )
    return key_id, secret


def default_transport(
    method: str,
    url: str,
    headers: Mapping[str, str],
    body: bytes | None,
    timeout: float,
) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, headers=dict(headers), method=method)
    safe_url = url.split("?", 1)[0]
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        try:
            return error.code, error.read()
        finally:
            error.close()
    except urllib.error.URLError as error:
        reason = error.reason
        if isinstance(reason, TimeoutError) or "timed out" in str(reason).lower():
            raise TimeoutError(f"{method} {safe_url} timed out") from None
        raise BrokerError(f"{method} {safe_url} failed: {reason}") from None
    except TimeoutError:
        raise TimeoutError(f"{method} {safe_url} timed out") from None
    except OSError as error:
        raise BrokerError(f"{method} {safe_url} failed: {error}") from None


@dataclass
class AlpacaPaperClient:
    key_id: str
    secret_key: str
    base_url: str = PAPER_BASE_URL
    timeout: float = 15.0
    transport: Transport = default_transport

    def __post_init__(self) -> None:
        if self.base_url.rstrip("/") != PAPER_BASE_URL:
            raise ValueError(f"only the Alpaca paper endpoint is allowed: {PAPER_BASE_URL}")

    def _call(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        payload: Mapping[str, Any] | None = None,
        allow_404: bool = False,
    ) -> Any:
        url = self.base_url.rstrip("/") + path
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        headers = {
            "APCA-API-KEY-ID": self.key_id,
            "APCA-API-SECRET-KEY": self.secret_key,
            "Accept": "application/json",
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
        status, raw = self.transport(method, url, headers, body, self.timeout)
        if status == 404 and allow_404:
            return None
        if status >= 400:
            detail = raw.decode("utf-8", "replace")[:200]
            raise BrokerError(f"{method} {path} failed with HTTP {status}: {detail}", status=status)
        if not raw:
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise BrokerError(f"{method} {path} returned invalid JSON: {error}", status=status) from error

    def get_account(self) -> dict[str, Any]:
        return self._call("GET", "/v2/account")

    def get_clock(self) -> dict[str, Any]:
        return self._call("GET", "/v2/clock")

    def get_calendar(self, start: date | None = None, end: date | None = None) -> list[dict[str, Any]]:
        params: dict[str, str] = {}
        if start is not None:
            params["start"] = start.isoformat()
        if end is not None:
            params["end"] = end.isoformat()
        return self._call("GET", "/v2/calendar", params=params or None) or []

    def get_positions(self) -> list[dict[str, Any]]:
        return self._call("GET", "/v2/positions") or []

    def get_open_orders(self) -> list[dict[str, Any]]:
        return self._call(
            "GET",
            "/v2/orders",
            params={"status": "open", "limit": 500, "direction": "desc"},
        ) or []

    def get_order(self, order_id: str) -> dict[str, Any]:
        return self._call("GET", f"/v2/orders/{urllib.parse.quote(order_id, safe='')}")

    def get_order_by_client_order_id(self, client_order_id: str) -> dict[str, Any] | None:
        return self._call(
            "GET",
            "/v2/orders:by_client_order_id",
            params={"client_order_id": client_order_id},
            allow_404=True,
        )

    def submit_order(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        return self._call("POST", "/v2/orders", payload=dict(payload))


def _clean_id_part(text: Any) -> str:
    cleaned = "".join(ch if (ch.isalnum() or ch in "-_") else "-" for ch in str(text).strip())
    return cleaned or "x"


def stable_client_order_id(strategy_version: Any, symbol: Any, session_date: Any, side: str) -> str:
    """Build one stable client order id for an intended session order."""
    if side not in ("buy", "sell"):
        raise ValueError("side must be buy or sell")
    session_text = session_date.isoformat() if isinstance(session_date, date) else str(session_date)
    value = "-".join(
        [
            "kestrel",
            _clean_id_part(strategy_version),
            _clean_id_part(symbol).upper(),
            _clean_id_part(session_text),
            side,
        ]
    )
    if len(value) > MAX_CLIENT_ORDER_ID:
        raise ValueError(f"client order id is longer than {MAX_CLIENT_ORDER_ID} characters")
    return value


def build_order_payload(
    *,
    symbol: Any,
    qty: int,
    side: str,
    client_order_id: str,
    limit_price: Decimal | None = None,
) -> dict[str, Any]:
    """Build a day order: a market order, or a limit order when a limit price is given."""
    if side not in ("buy", "sell"):
        raise ValueError("side must be buy or sell")
    if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
        raise ValueError("qty must be a positive whole number")
    if not symbol or not str(symbol).strip():
        raise ValueError("symbol is required")
    payload = {
        "symbol": str(symbol).upper(),
        "qty": str(qty),
        "side": side,
        "type": "market",
        "time_in_force": "day",
        "client_order_id": client_order_id,
    }
    if limit_price is not None:
        if not isinstance(limit_price, Decimal) or not limit_price.is_finite() or limit_price <= 0:
            raise ValueError("limit_price must be a positive Decimal")
        payload["type"] = "limit"
        payload["limit_price"] = str(limit_price)
    return payload


@dataclass(frozen=True)
class OrderResult:
    client_order_id: str
    outcome: str  # "existing", "planned", or "submitted"
    order: Mapping[str, Any] | None


def ensure_order(
    client: Any,
    payload: Mapping[str, Any],
    *,
    dry_run: bool = False,
    max_attempts: int = 2,
    retry_delay: float = 1.0,
    sleep: Callable[[float], Any] = time.sleep,
) -> OrderResult:
    """Place one idempotent order, looking up the client order id before any retry."""
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    client_order_id = payload.get("client_order_id")
    if not client_order_id:
        raise ValueError("payload needs client_order_id")
    existing = client.get_order_by_client_order_id(client_order_id)
    if existing is not None:
        return OrderResult(client_order_id, "existing", existing)
    if dry_run:
        return OrderResult(client_order_id, "planned", dict(payload))
    last_timeout: TimeoutError | None = None
    for attempt in range(max_attempts):
        if attempt > 0:
            if retry_delay:
                sleep(retry_delay)
            found = client.get_order_by_client_order_id(client_order_id)
            if found is not None:
                return OrderResult(client_order_id, "existing", found)
        try:
            order = client.submit_order(payload)
            return OrderResult(client_order_id, "submitted", order)
        except TimeoutError as error:
            last_timeout = error
    found = client.get_order_by_client_order_id(client_order_id)
    if found is not None:
        return OrderResult(client_order_id, "existing", found)
    raise BrokerError(
        f"order {client_order_id} timed out after {max_attempts} attempts and was not found at the broker"
    ) from last_timeout


def parse_timestamp(text: str) -> datetime:
    if not isinstance(text, str) or not text:
        raise ValueError("timestamp text is required")
    cleaned = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError as error:
        raise ValueError(f"invalid ISO 8601 timestamp: {text!r}") from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def latest_completed_session(
    calendar_entries: Sequence[Mapping[str, Any]], now_utc: datetime
) -> date | None:
    """Return the most recent session whose close time is at or before now."""
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    now_local = now_utc.astimezone(MARKET_TZ)
    latest: date | None = None
    for entry in calendar_entries:
        try:
            day = date.fromisoformat(entry["date"])
            pieces = str(entry["close"]).split(":")
            hour = int(pieces[0])
            minute = int(pieces[1]) if len(pieces) > 1 else 0
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        close_at = datetime(day.year, day.month, day.day, hour, minute, tzinfo=MARKET_TZ)
        if close_at <= now_local and (latest is None or day > latest):
            latest = day
    return latest


def check_data_freshness(
    latest_bar_day: date | None,
    calendar_entries: Sequence[Mapping[str, Any]],
    now_utc: datetime,
) -> tuple[bool, date | None]:
    expected = latest_completed_session(calendar_entries, now_utc)
    fresh = latest_bar_day is not None and expected is not None and latest_bar_day == expected
    return fresh, expected


def position_shares(positions: Sequence[Mapping[str, Any]], symbol: str) -> Decimal:
    total = Decimal("0")
    wanted = symbol.upper()
    for position in positions:
        if str(position.get("symbol", "")).upper() != wanted:
            continue
        try:
            total += Decimal(str(position.get("qty", "0")))
        except (InvalidOperation, ValueError):
            continue
    return total


def format_order(order: Mapping[str, Any]) -> str:
    return (
        f"client_order_id={order.get('client_order_id', '-')} "
        f"status={order.get('status', '-')} "
        f"side={order.get('side', '-')} qty={order.get('qty', '-')} "
        f"filled_qty={order.get('filled_qty', '0')} "
        f"filled_avg_price={order.get('filled_avg_price', '-')}"
        + (f" limit_price={order['limit_price']}" if order.get("limit_price") else "")
    )


def filled_trade_record(order: Mapping[str, Any]) -> dict[str, Any] | None:
    """Return a contract trade record for the shares a finished broker order filled.

    An order that ended part filled (a limit order can expire that way) records
    only the shares that filled.
    """
    if not isinstance(order, Mapping) or order.get("status") not in FINISHED_STATUSES:
        return None
    try:
        filled_qty = Decimal(str(order.get("filled_qty")))
        avg_price = Decimal(str(order.get("filled_avg_price")))
    except (InvalidOperation, TypeError):
        return None
    if not filled_qty.is_finite() or filled_qty <= 0:
        return None
    if not avg_price.is_finite() or avg_price <= 0:
        return None
    filled_at = order.get("filled_at") or order.get("updated_at") or order.get("created_at")
    if not filled_at:
        return None
    try:
        day = parse_timestamp(str(filled_at)).date()
    except ValueError:
        return None
    side = str(order.get("side", "")).lower()
    if side not in ("buy", "sell"):
        return None
    shares = int(filled_qty) if filled_qty == filled_qty.to_integral_value() else float(filled_qty)
    record = {
        "date": day.isoformat(),
        "side": side,
        "shares": shares,
        "fill_price": round(float(avg_price), 2),
    }
    symbol = str(order.get("symbol", "")).strip().upper()
    if symbol and symbol != "SPY":
        record["symbol"] = symbol
    return record


def main(argv: Sequence[str] | None = None, *, client: Any = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check Alpaca paper state and place idempotent paper orders."
    )
    parser.add_argument("--symbol", default="SPY")
    parser.add_argument("--csv", type=Path, metavar="PATH", help="local daily bars for the freshness check")
    parser.add_argument("--side", choices=("buy", "sell"))
    parser.add_argument("--qty", type=int)
    parser.add_argument("--session", metavar="YYYY-MM-DD", help="intended session date for the client order id")
    parser.add_argument("--strategy-version", default="v1")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="show the plan without sending an order (default)")
    mode.add_argument("--execute", action="store_true", help="send the paper order")
    parser.add_argument("--allow-stale", action="store_true", help="allow an order when local bars are stale")
    args = parser.parse_args(argv)

    dry_run = not args.execute
    if (args.side is None) != (args.qty is None):
        print("error: --side and --qty must be given together", file=sys.stderr)
        return 2

    try:
        broker = client if client is not None else build_client()
        clock = broker.get_clock()
        account = broker.get_account()
        positions = broker.get_positions()
        open_orders = broker.get_open_orders()
        now = parse_timestamp(clock.get("timestamp", ""))
        start = now.astimezone(MARKET_TZ).date() - timedelta(days=14)
        end = now.astimezone(MARKET_TZ).date()
        calendar = broker.get_calendar(start, end)
    except (BrokerError, TimeoutError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    symbol = args.symbol.upper()
    fresh: bool | None = None
    expected_session: date | None = None
    latest_bar: date | None = None
    if args.csv is not None:
        try:
            bars = trade.load_bars(args.csv)
        except OSError as error:
            print(f"error: cannot read {args.csv}: {error.strerror or error}", file=sys.stderr)
            return 1
        except (trade.CsvError, ValueError) as error:
            print(f"error: {args.csv}: {error}", file=sys.stderr)
            return 1
        latest_bar = bars[-1].day
        fresh, expected_session = check_data_freshness(latest_bar, calendar, now)

    print("Paper account check (Alpaca paper only)")
    print(f"  market open:        {bool(clock.get('is_open'))}")
    print(f"  clock timestamp:    {now.isoformat().replace('+00:00', 'Z')}")
    print(f"  account equity:     {account.get('equity', '-')}")
    print(f"  account cash:       {account.get('cash', '-')}")
    print(f"  {symbol} position:    {position_shares(positions, symbol)}")
    symbol_orders = [o for o in open_orders if str(o.get("symbol", "")).upper() == symbol]
    if symbol_orders:
        print("  pending orders:")
        for order in symbol_orders:
            print(f"    {format_order(order)}")
    else:
        print("  pending orders:     none")
    if args.csv is not None:
        label = "fresh" if fresh else "STALE"
        print(f"  data freshness:     {label} (latest bar {latest_bar}, last completed session {expected_session})")
    else:
        print("  data freshness:     not checked (no --csv)")

    if args.side is not None:
        try:
            session_date = date.fromisoformat(args.session) if args.session else now.astimezone(MARKET_TZ).date()
            client_order_id = stable_client_order_id(
                args.strategy_version, symbol, session_date, args.side
            )
            payload = build_order_payload(
                symbol=symbol, qty=args.qty, side=args.side, client_order_id=client_order_id
            )
        except ValueError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        if not dry_run and args.csv is not None and fresh is False and not args.allow_stale:
            print(
                "error: local bars are stale; refresh data or pass --allow-stale",
                file=sys.stderr,
            )
            return 1
        try:
            result = ensure_order(broker, payload, dry_run=dry_run)
        except (BrokerError, TimeoutError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        if result.outcome == "planned":
            print(
                f"dry-run: would submit paper {args.side} {symbol} qty {args.qty} "
                f"client_order_id={client_order_id}"
            )
        elif result.outcome == "existing":
            print(f"existing paper order (no new order sent): {format_order(result.order or {})}")
        else:
            print(f"submitted paper order: {format_order(result.order or {})}")
        if result.outcome != "planned" and result.order and result.order.get("id"):
            try:
                latest = broker.get_order(str(result.order["id"]))
            except (BrokerError, TimeoutError) as error:
                print(f"warning: cannot refresh order status: {error}", file=sys.stderr)
            else:
                if latest:
                    print(f"order status: {format_order(latest)}")
                    fill = filled_trade_record(latest)
                    if fill is not None:
                        print(
                            f"fill: {fill['date']} {fill['side']} "
                            f"{fill['shares']} @ {fill['fill_price']}"
                        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
