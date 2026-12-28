# Kestrel

A small trading bot prototype: a moving-average strategy and simulated order accounting.
Python 3.10+ and the standard library only. Run all commands from the repo root. If your
machine has only `python3`, use it in place of `python`.

## Files

- `strategy.py`: moving-average signal.
- `trade.py`: CLI and simulated order accounting (partner-owned).
- `sample_data/spy_sample.csv`: synthetic demo data.
- `tests/`: unit tests.

## Commands

Run the demo:

```bash
python trade.py --csv sample_data/spy_sample.csv
```

Run the strategy tests:

```bash
python -B -m unittest discover -s tests -p 'test_strategy.py' -v
```

Run all tests:

```bash
python -B -m unittest discover -s tests -v
```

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
- A fixed CSV is a historical replay. For a manual forward paper run, freeze the rules, use
  a CSV with exactly 50 warm-up bars before your declared start, then append each new
  completed session without changing prior rows. Keep weekly output snapshots so forward
  observations stay separate from old backtests. Each run rebuilds the same ledger plus any
  new trades. This prototype prices fills from the CSV open and has no broker connection.
