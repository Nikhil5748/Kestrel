"""Open the Kestrel dashboard in a browser, optionally with fresh results.

  python app.py            open the dashboard
  python app.py --update   fetch SPY prices, rerun the backtest, then open it

This server never places an order. The Forward paper view can ask it for the latest
S&P 500 quote, which is market data, and for the paper account's current value.
The account reading is for display only and leaves out account ids.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from collections.abc import Sequence
from datetime import datetime, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "docs"
DATA = ROOT / "data"
FIRST_PORT = 8000
PORTS_TO_TRY = 20
SP500_URL = (
    "https://query2.finance.yahoo.com/v8/finance/chart/%5EGSPC?interval=5m&range=1d"
)
BTC_URL = "https://query2.finance.yahoo.com/v8/finance/chart/BTC-USD?interval=1m&range=1d"
SP500_CACHE_SECONDS = 30
BTC_CACHE_SECONDS = 1
PAPER_BASE_URL = "https://paper-api.alpaca.markets"
ACCOUNT_CACHE_SECONDS = 1
_sp500_cache: dict[str, Any] = {"at": 0.0, "payload": None}
_btc_cache: dict[str, Any] = {"at": 0.0, "payload": None}
_account_cache: dict[str, Any] = {"at": 0.0, "payload": None}
_crypto_account_cache: dict[str, Any] = {"at": 0.0, "payload": None}


class QuoteError(RuntimeError):
    """The S&P 500 quote could not be read."""


class AccountError(RuntimeError):
    """The paper account value could not be read."""


def parse_quote(payload: dict[str, Any], name: str, symbol: str) -> dict[str, Any]:
    """Return the latest price and today's points from a Yahoo chart."""
    try:
        result = payload["chart"]["result"][0]
        meta = result["meta"]
        price = float(meta["regularMarketPrice"])
        previous = float(meta["previousClose"] if "previousClose" in meta else meta["chartPreviousClose"])
        moment = datetime.fromtimestamp(int(meta["regularMarketTime"]), tz=timezone.utc)
    except (KeyError, IndexError, TypeError, ValueError, OSError) as error:
        raise QuoteError(f"unexpected {name} quote: {error}") from error
    if price <= 0 or previous <= 0:
        raise QuoteError(f"{name} quote is missing a price")

    points = []
    timestamps = result.get("timestamp") or []
    closes = ((result.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
    for stamp, close in zip(timestamps, closes):
        if close is None:
            continue
        points.append(
            {
                "time": datetime.fromtimestamp(int(stamp), tz=timezone.utc).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
                "price": round(float(close), 2),
            }
        )

    change = price - previous
    return {
        "name": name,
        "symbol": symbol,
        "price": round(price, 2),
        "previous_close": round(previous, 2),
        "change": round(change, 2),
        "change_pct": round(change / previous * 100, 2),
        "as_of": moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "points": points,
    }


def parse_sp500(payload: dict[str, Any]) -> dict[str, Any]:
    """Return the latest S&P 500 level and today's prices from a Yahoo chart."""
    return parse_quote(payload, "S&P 500", "^GSPC")


def parse_btc(payload: dict[str, Any]) -> dict[str, Any]:
    """Return the latest Bitcoin price and today's prices from a Yahoo chart."""
    return parse_quote(payload, "Bitcoin", "BTC-USD")


def _money(value: Any, label: str) -> float:
    try:
        amount = float(value)
    except (TypeError, ValueError) as error:
        raise AccountError(f"paper account is missing {label}") from error
    if amount != amount:  # NaN
        raise AccountError(f"paper account is missing {label}")
    return round(amount, 2)


def parse_live_account(
    account: dict[str, Any], positions: list[dict[str, Any]] | None, as_of: datetime | None = None
) -> dict[str, Any]:
    """Return the display fields only. Account ids and raw broker rows stay out."""
    equity = _money(account.get("equity"), "a value")
    if equity <= 0:
        raise AccountError("paper account is missing a value")
    cash = _money(account.get("cash"), "cash")
    shares = 0
    sso_shares = 0
    price = None
    sso_price = None
    for position in positions or []:
        symbol = position.get("symbol")
        if symbol not in {"SPY", "SSO"}:
            continue
        try:
            quantity = int(round(float(position.get("qty"))))
        except (TypeError, ValueError) as error:
            raise AccountError(f"paper account is missing its {symbol} shares") from error
        mark = None
        if position.get("current_price") not in (None, ""):
            mark = _money(position.get("current_price"), f"the {symbol} price")
        if symbol == "SPY":
            shares = quantity
            price = mark
        else:
            sso_shares = quantity
            sso_price = mark
    moment = as_of or datetime.now(timezone.utc)
    return {
        "equity": equity,
        "cash": cash,
        "shares": shares,
        "sso_shares": sso_shares,
        "price": price,
        "sso_price": sso_price,
        "as_of": moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def parse_crypto_fills(orders: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Return filled Bitcoin orders only. Order ids and raw broker rows stay out."""
    fills = []
    for order in orders or []:
        symbol = str(order.get("symbol", "")).upper().replace("/", "")
        if symbol not in {"BTCUSD", "BTC"}:
            continue
        try:
            shares = float(order.get("filled_qty"))
            price = float(order.get("filled_avg_price"))
        except (TypeError, ValueError):
            continue
        side = str(order.get("side", "")).lower()
        stamp = order.get("filled_at") or order.get("updated_at") or order.get("created_at")
        if shares <= 0 or price <= 0 or side not in {"buy", "sell"} or not stamp:
            continue
        try:
            day = datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).date().isoformat()
        except ValueError:
            continue
        fills.append({"date": day, "side": side, "shares": shares, "fill_price": round(price, 2)})
    fills.sort(key=lambda item: (item["date"], item["side"]))
    return fills


def parse_crypto_account(
    account: dict[str, Any],
    positions: list[dict[str, Any]] | None,
    orders: list[dict[str, Any]] | None = None,
    as_of: datetime | None = None,
) -> dict[str, Any]:
    """Return the crypto display fields only. Account ids stay out."""
    equity = _money(account.get("equity"), "a value")
    if equity <= 0:
        raise AccountError("paper account is missing a value")
    cash = _money(account.get("cash"), "cash")
    shares = 0.0
    price = None
    for position in positions or []:
        symbol = str(position.get("symbol", "")).upper().replace("/", "")
        if symbol not in {"BTCUSD", "BTC"}:
            continue
        try:
            shares = float(position.get("qty"))
        except (TypeError, ValueError) as error:
            raise AccountError("paper account is missing its Bitcoin quantity") from error
        if position.get("current_price") not in (None, ""):
            price = _money(position.get("current_price"), "the Bitcoin price")
    moment = as_of or datetime.now(timezone.utc)
    return {
        "equity": equity,
        "cash": cash,
        "shares": shares,
        "price": price,
        "fills": parse_crypto_fills(orders),
        "as_of": moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def _alpaca_get(path: str, key_name: str = "ALPACA_API_KEY_ID", secret_name: str = "ALPACA_API_SECRET_KEY") -> Any:
    key = os.environ.get(key_name, "").strip()
    secret = os.environ.get(secret_name, "").strip()
    if not key or not secret:
        raise AccountError("the live paper account is not configured")
    request = urllib.request.Request(
        PAPER_BASE_URL + path,
        headers={
            "APCA-API-KEY-ID": key,
            "APCA-API-SECRET-KEY": secret,
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise AccountError(f"cannot read the paper account: {error}") from error


def live_account() -> dict[str, Any]:
    """Read the paper account value, reusing a reading for one second."""
    now = time.time()
    cached = _account_cache["payload"]
    if cached is not None and now - _account_cache["at"] < ACCOUNT_CACHE_SECONDS:
        return cached
    try:
        payload = parse_live_account(_alpaca_get("/v2/account"), _alpaca_get("/v2/positions"))
    except AccountError:
        raise
    except (TypeError, ValueError, KeyError) as error:
        raise AccountError(f"cannot read the paper account: {error}") from error
    _account_cache["at"] = now
    _account_cache["payload"] = payload
    return payload


def live_crypto_account() -> dict[str, Any]:
    """Read the crypto paper account value, reusing a reading for one second."""
    now = time.time()
    cached = _crypto_account_cache["payload"]
    if cached is not None and now - _crypto_account_cache["at"] < ACCOUNT_CACHE_SECONDS:
        return cached
    try:
        try:
            orders = _alpaca_get(
                "/v2/orders?status=closed&limit=100&direction=desc",
                "ALPACA_CRYPTO_API_KEY_ID",
                "ALPACA_CRYPTO_API_SECRET_KEY",
            )
        except AccountError:
            orders = []
        payload = parse_crypto_account(
            _alpaca_get("/v2/account", "ALPACA_CRYPTO_API_KEY_ID", "ALPACA_CRYPTO_API_SECRET_KEY"),
            _alpaca_get("/v2/positions", "ALPACA_CRYPTO_API_KEY_ID", "ALPACA_CRYPTO_API_SECRET_KEY"),
            orders if isinstance(orders, list) else [],
        )
    except AccountError:
        raise
    except (TypeError, ValueError, KeyError) as error:
        raise AccountError(f"cannot read the crypto paper account: {error}") from error
    _crypto_account_cache["at"] = now
    _crypto_account_cache["payload"] = payload
    return payload


def _yahoo_quote(
    url: str, parser, cache: dict[str, Any], label: str, cache_seconds: float = SP500_CACHE_SECONDS
) -> dict[str, Any]:
    now = time.time()
    cached = cache["payload"]
    if cached is not None and now - cache["at"] < cache_seconds:
        return cached
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Kestrel dashboard)"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            payload = parser(json.loads(response.read().decode("utf-8")))
    except (urllib.error.URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError, QuoteError) as error:
        raise QuoteError(f"cannot read the {label} quote: {error}") from error
    cache["at"] = now
    cache["payload"] = payload
    return payload


def sp500_quote() -> dict[str, Any]:
    """Fetch the S&P 500 quote, reusing a reading for a few seconds."""
    return _yahoo_quote(SP500_URL, parse_sp500, _sp500_cache, "S&P 500")


def btc_quote() -> dict[str, Any]:
    """Fetch the Bitcoin quote, reusing a reading for a few seconds."""
    return _yahoo_quote(BTC_URL, parse_btc, _btc_cache, "Bitcoin", BTC_CACHE_SECONDS)


class QuietHandler(SimpleHTTPRequestHandler):
    """Serve files without printing a line for every request."""

    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/api/sp500":
            self.send_quote(sp500_quote)
            return
        if path == "/api/btc":
            self.send_quote(btc_quote)
            return
        if path == "/api/account":
            self.send_account(live_account)
            return
        if path == "/api/crypto-account":
            self.send_account(live_crypto_account)
            return
        if path == "/api/crypto-status":
            self.send_crypto_status()
            return
        if path == "/api/crypto-mode":
            self.send_crypto_mode()
            return
        super().do_GET()

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        if path != "/api/crypto-mode":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            mode = str(payload.get("mode", ""))
            if mode not in {"btc3", "aggressive"}:
                raise ValueError("Choose btc3 or aggressive.")
            import crypto

            saved = crypto.save_mode(mode)
            body = json.dumps({"mode": saved, "started": False}).encode("utf-8")
            status = 200
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError, OSError) as error:
            body = json.dumps({"error": str(error)}).encode("utf-8")
            status = 400
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_quote(self, loader) -> None:
        try:
            body = json.dumps(loader()).encode("utf-8")
            status = 200
        except QuoteError as error:
            body = json.dumps({"error": str(error)}).encode("utf-8")
            status = 502
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_crypto_mode(self) -> None:
        try:
            import crypto

            body = json.dumps({"mode": crypto.load_mode()}).encode("utf-8")
            status = 200
        except OSError as error:
            body = json.dumps({"error": str(error)}).encode("utf-8")
            status = 502
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_crypto_status(self) -> None:
        try:
            snapshot = json.loads((ROOT / "docs" / "data" / "crypto_paper.json").read_text(encoding="utf-8"))
            record = json.loads((ROOT / "docs" / "data" / "crypto_record.json").read_text(encoding="utf-8"))
            decisions = record.get("decisions") if isinstance(record, dict) else []
            body = json.dumps({"snapshot": snapshot, "decisions": decisions if isinstance(decisions, list) else []}).encode(
                "utf-8"
            )
            status = 200
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            body = json.dumps({"error": f"cannot read the latest crypto result: {error}"}).encode("utf-8")
            status = 502
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_account(self, loader) -> None:
        try:
            body = json.dumps(loader()).encode("utf-8")
            status = 200
        except AccountError as error:
            body = json.dumps({"error": str(error)}).encode("utf-8")
            status = 502
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class DashboardServer(ThreadingHTTPServer):
    def handle_error(self, request: object, client_address: object) -> None:
        # Browsers often drop a connection early, for example on a page reload.
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


def make_server(first_port: int = FIRST_PORT) -> ThreadingHTTPServer:
    """Serve docs/ to this computer only, on the first free port."""
    handler = partial(QuietHandler, directory=str(DOCS))
    for port in range(first_port, first_port + PORTS_TO_TRY):
        try:
            return DashboardServer(("127.0.0.1", port), handler)
        except OSError:
            continue
    raise OSError(f"ports {first_port} to {first_port + PORTS_TO_TRY - 1} are all in use")


def last_day(path: Path) -> str:
    """Return the date of a snapshot's last equity record, or "" if it has none."""
    if not path.exists():
        return ""
    equity = json.loads(path.read_text(encoding="utf-8"))["equity"]
    return equity[-1]["date"] if equity else ""


def publish_snapshots(source: Path = DATA, target: Path = DOCS / "data") -> list[str]:
    """Copy valid snapshots from data/ to the dashboard and return their names.

    Every snapshot is checked before any is written, so a bad file changes nothing.
    A snapshot that ends earlier than the one on the dashboard is skipped, because
    the price feed sometimes leaves out the latest day for a while.
    """
    import contract

    snapshots = {}
    for mode in (contract.MODE_HISTORICAL, contract.MODE_FORWARD):
        path = source / f"{mode}.json"
        if not path.exists():
            continue
        try:
            snapshot = json.loads(path.read_text(encoding="utf-8"))
            contract.validate_snapshot(snapshot)
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from error
        if snapshot["mode"] != mode:
            raise ValueError(f"{path}: mode must be {mode}")
        ours, shown = last_day(path), last_day(target / path.name)
        if ours < shown:
            print(
                f"Kept the dashboard's {path.name}: it runs to {shown}, "
                f"but the new one stops at {ours or 'no records'}."
            )
            continue
        snapshots[path.name] = snapshot
    for name, snapshot in snapshots.items():
        contract.write_snapshot(target / name, snapshot)
    return list(snapshots)


def update() -> bool:
    """Fetch prices, rerun the backtest, and publish the results to the dashboard."""
    import fetch_spy
    import trade

    prices = DATA / "spy_daily.csv"
    if fetch_spy.main(["--out", str(prices), "--meta", str(DATA / "spy_daily.meta.json")]):
        return False
    if trade.main(["--csv", str(prices), "--export", str(DATA / "historical_backtest.json")]):
        return False
    print()
    try:
        names = publish_snapshots()
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return False
    print(f"Dashboard updated: {', '.join(names) or 'nothing newer to show'}")
    return True


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Open the Kestrel dashboard in a browser.")
    parser.add_argument(
        "--update",
        action="store_true",
        help="fetch SPY prices and rerun the backtest first (needs internet)",
    )
    parser.add_argument(
        "--no-browser", action="store_true", help="start the dashboard without opening a browser"
    )
    args = parser.parse_args(argv)

    if args.update:
        if sys.version_info < (3, 10):
            print("error: --update needs Python 3.10 or newer", file=sys.stderr)
            return 1
        if not update():
            print("The dashboard was not updated and keeps its earlier results.", file=sys.stderr)
            return 1

    try:
        server = make_server()
    except OSError as error:
        print(f"error: cannot start the dashboard: {error}", file=sys.stderr)
        return 1
    url = f"http://localhost:{server.server_port}/"
    print(f"Kestrel is open at {url}")
    print("Keep this window open while you use it. Press Control+C to stop.", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nKestrel stopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
