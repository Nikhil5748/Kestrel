# Kestrel. -----> LIVE AT https://kestrel-snowy-pi.vercel.app/

A small trading bot prototype: a moving-average strategy and simulated order accounting.
Python 3.10+ and the standard library only. Run all commands from the repo root. If your
machine has only `python3`, use it in place of `python`.

## Open the app

On a Mac, double-click `Open Kestrel.command`. On any computer, run:

```bash
python app.py
```

The dashboard opens in your browser. It shows the strategy beside a buy-and-hold of SPY,
the S&P 500 fund it trades, and the profit or loss from $10,000. On Forward paper it also
shows each day's result from Day 1 on Dec 30, 2026, what the bot did that day, the live S&P 500 index level and today's chart, refreshed
about once a minute, and the paper account's current value, refreshed about every 2 seconds while the page is open. On Crypto ventures the Bitcoin price, paper account value, fills, and the bot's profit or loss refresh about every second. The profit or loss uses the live Bitcoin price to mark any Bitcoin the bot holds. That quote is market data. The live account value is for display only. The saved daily record is unchanged. To fetch the latest SPY
prices and rerun the backtest first, run `python app.py --update`. This needs internet but
no account, and it never places an order. Press Control+C in the terminal window to stop.

## Files

- `app.py`: opens the dashboard, with an optional results update.
- `Open Kestrel.command`: double-click launcher for Mac.
- `strategy.py`: moving-average signal (strategy version `v1`).
- `trade.py`: CLI, simulated order accounting, and historical snapshot export.
- `contract.py`: shared JSON contract (schema version 1), validation, and snapshot writer.
- `fetch_spy.py`: fetch SPY daily bars into `data/spy_daily.csv` plus a metadata file.
- `paper.py`: Alpaca paper-only checks and idempotent order placement.
- `forward.py`: forward paper session runner, state file, and snapshot export.
- `crypto.py` and `crypto_strategy.py`: Bitcoin paper run for the separate Crypto ventures account.
- `weekly.py`: build a weekly results entry from a snapshot JSON.
- `sample_data/spy_sample.csv`: synthetic demo data.
- `tests/`: unit tests.
- `METHODOLOGY.md`: evaluation and forward-run assumptions.
- `FORWARD_RESEARCH.md`: research plan for the Forward paper goal of outperforming the S&P 500. The live v1 bot is unchanged.
- `THE_ALGORITHM.md`: the short statement of the optimal Forward paper algorithm.
- `CONTRIBUTING.md`: contributor rules and three bounded issues.
- `WEEKLY_RESULTS.md`: weekly snapshot entry template and ownership.
- `vercel.json`, `api/sp500.js`, `api/btc.js`, `api/account.js`, `api/crypto-account.js`, `api/crypto-status.js`, `api/crypto-mode.js`, `api/daily.js`, `api/close.js`, and `api/crypto.js`: public dashboard deploy, the live quotes, the latest Bitcoin paper result, and the starters for the morning run, the close mark, and the Bitcoin session.
- `run/forward_state.json` and `run/crypto_state.json`: sanitized paper-run state used by the cloud jobs.
- `.github/workflows/daily.yml`, `.github/workflows/close.yml`, and `.github/workflows/crypto.yml`: weekday paper run, the after-close comparison mark, and the daily Bitcoin session, with no local computer needed.
- `data/`: local private working files (gitignored; not committed).

## Dashboard

The public dashboard is at <https://kestrel-snowy-pi.vercel.app/>.
The weekday paper run happens on GitHub Actions, so no local computer needs to be on.
Vercel starts that GitHub job each weekday morning, because GitHub's own timer can start hours late or not at all.
That job fetches prices, runs the paper session, and publishes the sanitized snapshot.
After the close, Vercel starts a second GitHub job that marks the buy-and-hold comparison at that day's SPY close, without placing an order.
Dashboard owner publishes the dashboard from `docs/`.
The backend exports sanitized JSON snapshots under `data/`. `python app.py --update` checks
them against the contract and copies them to `docs/data/`, and the dashboard owner commits
the result. It skips a snapshot that ends earlier than the one already on the dashboard.

## Commands

Run the demo:

```bash
python trade.py --csv sample_data/spy_sample.csv
```

Run all tests:

```bash
python -B -m unittest discover -s tests -v
```

Fetch real SPY daily bars (Yahoo Finance chart API, 5 years) and write the local files:

```bash
python fetch_spy.py
# writes data/spy_daily.csv and data/spy_daily.meta.json
```

Run the historical backtest and export its shared-contract JSON:

```bash
python trade.py --csv data/spy_daily.csv --export data/historical_backtest.json
```

Check the Alpaca paper account and preview an order (dry run is the default):

```bash
python paper.py --csv data/spy_daily.csv --side buy --qty 1 --dry-run
```

Write a pending forward snapshot without broker access (for example when the market is
closed before the run starts):

```bash
python forward.py --pending --export data/forward_paper.json
```

Preview a forward paper session (sends no order and writes no files):

```bash
python forward.py --csv data/spy_daily.csv --state run/forward_state.json --dry-run
```

Do not run `forward.py --execute` by hand for the tracked run. The GitHub job does that on
weekdays and keeps the only up-to-date state in `run/forward_state.json`.

Build a weekly results entry from a snapshot:

```bash
python weekly.py --snapshot data/historical_backtest.json
```

## Secrets

Never commit credentials or account IDs. Copy `.env.example` values into your shell
export or local untracked file:

```bash
export ALPACA_API_KEY_ID=your-paper-key-id
export ALPACA_API_SECRET_KEY=your-paper-secret-key
export ALPACA_CRYPTO_API_KEY_ID=your-crypto-paper-key-id
export ALPACA_CRYPTO_API_SECRET_KEY=your-crypto-paper-secret-key
```

The code forces the Alpaca paper endpoint (`https://paper-api.alpaca.markets`). It never
prints the keys. Raw bars and account data stay under the gitignored `data/` directory.

## Demo fixture

`sample_data/spy_sample.csv` is **synthetic**. It is not real SPY history, even though the
name says spy. It only checks execution mechanics. The rows are 80 dated synthetic bars,
one per weekday, in increasing date order:

- Rows 1–30: close 100.
- Rows 31–50: close 120.
- Rows 51–80: close 80.
- Open equals close, high is one above close, low is one below close, volume is 1000.

Expected demo outcome: one buy and one sell, both at 80. Ending equity is $10,000 for both
the strategy and the benchmark, so the dollar P&L is $0 and the return is 0% for both. The
zero return only verifies the mechanics. Real historical or forward paper results depend on
the bars you supply.

## CSV format

Header: `date,open,high,low,close,volume`. Each file has one symbol. Each row is one
completed daily bar. Dates are ISO dates (`YYYY-MM-DD`) in strictly increasing order. OHLC
values are positive and finite. Volume is a nonnegative integer. A file needs at least 51
rows.

## Strategy

`strategy.py` exports `target_position(closes: Sequence[float]) -> bool | None`. The CLI
passes closes through the previous bar only.

- Fewer than 50 closes: returns `None` (no target yet).
- Average of the last 20 closes above the average of the last 50: returns `True`.
- Otherwise, including equal averages: returns `False`.

## Historical evaluation

See `METHODOLOGY.md` for the full record. In short: signal v1 is fixed (20/50-day moving
average), the feed is Yahoo Finance daily SPY bars, the first 50 bars are warm-up, and the
signal uses completed closes through the previous bar with execution at the next open.
Costs, slippage, interest, and dividends are excluded for both the strategy and the
buy-and-hold benchmark. Maximum drawdown is the largest percentage decline from a prior
peak in the strategy equity series.

Local evaluation run on 2026-12-29 (UTC): 1,254 bars from 2021-12-29 to 2026-12-28,
1,204 evaluation bars from 2022-03-11 to 2026-12-28, 22 fills, strategy return 14.16%,
benchmark return 71.41%, max drawdown 22.01%. Sanitized export:
`data/historical_backtest.json`.

## Simulation

- Start with $10,000 in simulated cash.
- On the next bar's open, enter with as many whole shares as cash allows, or sell the whole
  position.
- No leverage and no shorts. A repeated target makes no trade.
- Fees, slippage, dividends, and interest are zero in this prototype.
- The buy-and-hold benchmark starts with the same cash on the first eligible execution bar
  (row 51). It buys whole shares at that open and keeps leftover cash. Both portfolios are
  valued at the final close.
- There is no automatic sale at the end. The CLI prints each simulated fill and summarizes
  trade count, ending equity, dollar P&L, percentage return, and benchmark return.
- A fixed CSV is a historical replay. `trade.py` prices fills from the CSV open and has no
  broker connection. Forward paper trading is separate and uses Alpaca paper only.

## Forward paper run

`forward.py` runs the tracked forward experiment on paper. Rules:

- Local SPY bars must have 50 warm-up bars plus completed sessions. The run refuses stale
  data (the latest bar must match the last completed US session from the broker calendar).
- The signal uses closes through the latest completed bar. On an open market day it sends
  an order for the current paper session. On a closed market it sends no order: before the
  start it exports a `pending` snapshot, and after the start it keeps the active state.
- A buy is a limit order priced 2% above the last close, for as many whole shares as the
  account's cash covers at that price. The broker never fills above the limit, so a buy
  cannot cost more than cash (no leverage). A buy that does not fill expires at the close,
  and the next session decides again. A sell is a market order for the whole position.
- Each intended session order uses a stable client order id
  (`kestrel-<version>-<symbol>-<session>-<side>`). The broker is looked up by that id before
  any submit or retry, so a repeated run or an ambiguous timeout cannot create a duplicate.
- The state file records the strategy version, first eligible session, opening equity,
  benchmark start, every decision (including no-trade), broker-confirmed fills, and daily
  equity marks. Paper orders are opt-in with `--execute`; the default is a dry-run preview.
- The active snapshot is built from broker-confirmed fills and account equity, and validates
  against the shared contract with `mode: forward_paper`.

Smoke-test paper buys and sells outside the tracked experiment, or reset the paper account
to a clean baseline before starting the tracked run. Never use live trading keys.

## Crypto ventures

`crypto.py` runs a separate Bitcoin paper experiment. It uses `ALPACA_CRYPTO_API_KEY_ID` and
`ALPACA_CRYPTO_API_SECRET_KEY`, never the SPY keys. The dashboard can switch between two
rules. `btc3` holds Bitcoin when the latest completed daily close is above the close from
30 days earlier, and otherwise holds cash. The aggressive rule does the same comparison on
completed 5-minute closes, against the close from 15 minutes earlier, and every check buys
or sells. A buy uses 98% of cash. The comparison buys and holds Bitcoin
from the first session.

```bash
python crypto.py
python crypto.py --execute
```

`python crypto.py` is a dry run and sends no order. Do not run `--execute` by hand for the
tracked run. The GitHub job checks every 5 minutes and follows the saved rule in
`docs/data/crypto_mode.json`. A dashboard click saves that file immediately, so a refresh
keeps the chosen rule.

## Weekly snapshots and release

- **Vercel** starts the weekday paper run. **GitHub Actions** fetches bars, runs the paper
  session, and commits the sanitized snapshot to `docs/data/forward_paper.json`. The public
  dashboard reads it there.
- **Bikesh (backend)** pulls `main` and builds the weekly entry with
  `python weekly.py --snapshot docs/data/forward_paper.json`.
- **Dashboard owner** publishes dashboard changes. Only derived metrics and simulated/paper trade summaries are published.
- Raw data, credentials, and account IDs stay private under `data/` or the environment.
- Release `v0.1.0` after both partners check the merged repo and published dashboard against
  the latest snapshots. The release must run from a fresh clone with no credentials:
  `python trade.py --csv sample_data/spy_sample.csv` and the full test suite must pass.

## Contributing

See `CONTRIBUTING.md` for branch rules, the contract-change process, and three bounded
issues ready to open on GitHub.
