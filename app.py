"""Open the Kestrel dashboard in a browser, optionally with fresh results.

  python app.py            open the dashboard
  python app.py --update   fetch SPY prices, rerun the backtest, then open it

Nothing here contacts a broker or places an order.
"""

from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from collections.abc import Sequence
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "docs"
DATA = ROOT / "data"
FIRST_PORT = 8000
PORTS_TO_TRY = 20


class QuietHandler(SimpleHTTPRequestHandler):
    """Serve files without printing a line for every request."""

    def log_message(self, format: str, *args: object) -> None:
        pass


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
