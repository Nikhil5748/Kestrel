# Methodology

This file records the assumptions for the historical evaluation and the forward paper run.
The strategy rule is locked as version `v1` before viewing held-out results.

## Strategy rule (v1, locked)

- Signal: 20/50-day simple moving average crossover.
- Long when the average of the last 20 closes is above the average of the last 50 closes.
- Flat otherwise, including equal averages.
- Long-only, no leverage, no shorts.
- The signal is computed from completed closes only.
- Execution is modeled at the next bar's open.
- Whole shares only. A repeated target makes no trade.
- Strategy implementation: `strategy.py` (`target_position`). The rule is not changed after
  evaluation results are seen.

## Historical evaluation

- **Instrument:** SPY (SPDR S&P 500 ETF Trust).
- **Feed:** Yahoo Finance chart API v8, `https://query2.finance.yahoo.com/v8/finance/chart/SPY`,
  daily interval, 5-year range. Fetched by `fetch_spy.py`.
- **Fetched at (UTC):** 2026-12-29T00:03Z.
- **Bars:** 1,254 daily bars from 2021-12-29 to 2026-12-28.
- **Completed bar cutoff:** 2026-12-28. `fetch_spy.py` excludes the current UTC date by
  default so an in-progress session never enters the file; the recorded cutoff is the last
  bar kept. The feed can omit the latest close for some hours after a session. The fetch
  then takes that close from the feed's own session summary, and fails if it cannot, so it
  never writes a series that silently stops a day early.
- **Warm-up:** 50 bars (2021-12-29 to 2022-03-10). Warm-up bars cannot trade.
- **Evaluation dates:** 2022-03-11 to 2026-12-28 (1,204 bars).
- **Execution model:** the signal for each evaluation bar uses closes through the previous
  bar; the resulting order fills at the current bar's open.
- **Costs:** zero commission, zero slippage, zero interest.
- **Dividends:** excluded. Strategy and benchmark both use price-only SPY bars (no dividend
  reinvestment), so the comparison uses the same assumptions.
- **Benchmark:** buy-and-hold. Starts with the same $10,000 on the first eligible execution
  bar (2022-03-11), buys whole shares at that bar's open, keeps leftover cash, and is valued
  at each close on the same evaluation dates.
- **Starting cash:** $10,000.
- **Max drawdown:** largest percentage decline from any prior peak in the strategy equity
  series, reported as a nonnegative magnitude in percentage points.
- **No automatic sale:** open holdings at the end are valued at the final close.
- **Reproduce:** `python fetch_spy.py`, then
  `python trade.py --csv data/spy_daily.csv --export data/historical_backtest.json`.

Result (from the export above): 22 fills, strategy return 14.16%, benchmark return 71.41%,
max drawdown 22.01%. The CSV is a real SPY daily series from Yahoo Finance; the synthetic
fixture in `sample_data/` is only for mechanics tests.

## Forward paper run

- **Rule from the next open session after 31 Dec 2026:** version `ket15`. On the first
  session processed in each month, SPY is risk-on when its latest adjusted close is above
  the adjusted close from 252 sessions earlier. Risk-on holds half the account in SPY and
  half in SSO. Otherwise the account holds cash. The mix is repaired if SPY's share drifts
  more than 5 percentage points from 50%. Whole shares only. The account does not borrow.
  Earlier forward sessions stay in the record, including the 30 Dec 2026 one-day test and
  the 31 Dec 2026 v1 cash day.

- **One-day exception (2026-12-30):** at the owner's request, `day_test.py` paused v1 for
  this session, bought SPY, and sold it two minutes before the close. That day's result
  stays in the record and is not a v1 result.

- **Broker:** Alpaca paper only (`https://paper-api.alpaca.markets`). The client rejects any
  other base URL.
- **Credentials:** environment variables `ALPACA_API_KEY_ID` and
  `ALPACA_API_SECRET_KEY`. Keys are never stored in source, fixtures, exports, or output.
- **Start:** the first eligible open market session processed by `forward.py --execute`.
- **Recorded baseline in `run/forward_state.json`:** strategy version, start date, opening
  equity (paper account equity), benchmark start price (latest completed SPY close before
  the first eligible session), benchmark shares and cash, decisions, fills, and equity marks.
- **Data:** local SPY daily bars with 50 warm-up bars plus completed sessions. The latest bar
  must equal the last completed US session from the broker calendar; otherwise no trade is
  made.
- **Order rule:** one day order for whole shares on the current paper session. Buy when the
  target is long and the account is flat; sell the whole position when the target is flat.
  Pending orders block new orders.
- **No leverage:** a buy is a limit order priced 2% above the latest completed close, for
  `floor(cash / limit price)` shares. The broker never fills above the limit, so the cost
  stays within the account's cash even when the market opens higher. Margin buying power is
  never used. A buy that does not fill (the price stayed more than 2% above that close)
  expires at the session close, and the next session decides again. A sell is a market
  order. The historical backtest sizes buys at the open instead, so a forward buy can hold
  up to 2% more cash than the backtest would.
- **Idempotency:** client order id `kestrel-<version>-<symbol>-<session>-<side>`. The broker is
  looked up by this id before the first submit and before every retry after a timeout. A
  repeated run reuses the existing order.
- **Fills:** recorded from broker order status (`filled_qty`, `filled_avg_price`, `filled_at`)
  once an order is finished. A buy that expires part filled records the shares that filled.
  A run waits a few seconds for its order to fill. A fill that arrives later is recorded by
  the next run.
- **Equity marks:** strategy equity from the paper account; benchmark equity marked with the
  latest completed local SPY close. After each session closes, the same day's record is
  marked again at that day's SPY close, so the buy-and-hold comparison includes the day
  that just finished. Returns and drawdown use the same formulas as the historical export.
  While the dashboard is open, it can also show the paper account's current value about
  every 2 seconds. That live reading is display only and does not change the saved daily
  record.
- **Snapshots:** `data/forward_paper.json` follows `contract.py` (`schema_version` 1). When
  the market is closed before the run starts, the snapshot is `pending` with null metrics and
  empty series. After a run it is `active`, even with zero fills.
- **Daily run:** GitHub Actions runs the session on weekdays and commits the sanitized
  snapshot to `docs/data/`. Bikesh builds the weekly entry from that snapshot.

## Paper smoke check (manual, credentials required)

```bash
export ALPACA_API_KEY_ID=...
export ALPACA_API_SECRET_KEY=...
python paper.py --csv data/spy_daily.csv --side buy --qty 1 --dry-run
# Review market state, freshness, holdings, and pending orders, then:
python paper.py --csv data/spy_daily.csv --side buy --qty 1 --execute
python paper.py --csv data/spy_daily.csv --side sell --qty 1 --execute
```

Run smoke tests outside the tracked experiment, or reset the paper account to a clean
baseline before starting the tracked forward run.

## Crypto ventures paper run

- **Account:** a separate Alpaca paper account. Credentials are `ALPACA_CRYPTO_API_KEY_ID`
  and `ALPACA_CRYPTO_API_SECRET_KEY`. The SPY keys are not used.
- **Instrument:** `BTC/USD`. Fractional quantity is allowed. No leverage and no shorts.
- **Rule (btc3):** hold Bitcoin when the latest completed daily close is above the close from
  30 days earlier. Otherwise hold cash. Equal closes count as cash. The bot may check
  through the day, but a few minutes of price noise does not change the daily decision.
- **Aggressive rule:** the same comparison on completed 5-minute closes, against the close
  from 15 minutes earlier. Every check buys or sells. If the account is already long on an
  up signal, it sells and buys again. If the account is already in cash on a down signal,
  it buys and sells again. The dashboard can switch between this rule and `btc3`.
- **Prices:** for `btc3`, Yahoo Finance `BTC-USD` hourly bars, rolled into one close per
  completed UTC day. Today is dropped. The last hourly close of the day is used because the
  daily candle can be missing. The aggressive rule uses completed Yahoo `BTC-USD` 5-minute bars.
- **Orders:** one market order when the selected target differs from the position.
  A buy uses 98% of cash as notional. A sell sells the held quantity, floored to 0.0001 BTC.
  A leftover smaller than 0.0001 BTC counts as cash, so it does not block the next buy.
- **Benchmark:** buy and hold Bitcoin. It starts with the opening paper equity on the first
  session and is marked at that session's completed close.
- **Schedule:** every 5 minutes. Each finished check starts the next one, because the
  GitHub schedule can be delayed or skipped. GitHub Actions records the sanitized snapshot in
  `docs/data/crypto_paper.json`.
- **Rule change:** Day 1 started on `btc1`, the 30-day daily rule, and stayed in cash. At
  the owner's request the run then bought Bitcoin and switched to `btc2`, a 5-minute rule.
  That rule bought and sold on short moves and lost money. The run then switched to `btc3`,
  the 30-day daily rule. A historical replay of that daily rule is not a forecast. Past
  results do not predict future ones.
