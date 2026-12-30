# Weekly results

## Ownership

- **GitHub Actions** runs each weekday paper session and commits the sanitized snapshot to
  `docs/data/forward_paper.json`.
- **Bikesh (backend)** pulls `main` and produces the weekly entry with
  `python weekly.py --snapshot docs/data/forward_paper.json`.
- **Dashboard owner** publishes the weekly entry and dashboard changes.
- Publish only derived metrics and paper/simulated trade summaries. Never publish
  credentials, account IDs, or raw broker data.

## Entry template

```markdown
### Week ending YYYY-MM-DD

- Latest session covered: YYYY-MM-DD
- Strategy return: X.XX%
- Benchmark return: X.XX%
- Max drawdown: X.XX%
- Number of fills: N
- Snapshot: docs/data/forward_paper.json
```

Run `python weekly.py --snapshot <snapshot.json>` to fill the values from a valid snapshot.

## Prepared entry (historical baseline, before forward start)

### Baseline through 2026-12-28 (`historical_backtest`, v1)

- Mode: `historical_backtest` (active)
- Strategy version: `v1`
- Latest session covered: 2026-12-28
- Strategy return: 14.16%
- Benchmark return: 71.41%
- Max drawdown: 22.01%
- Number of fills: 22
- Snapshot: `data/historical_backtest.json`

The forward paper snapshot is `docs/data/forward_paper.json`. Until the first eligible
open session runs, its status is `pending` and the weekly entry fields are `n/a`.
