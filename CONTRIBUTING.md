# Contributing

## Ownership and branches

- Start each branch from updated `main`. Use separate branches or clones per owner.
- **Bikesh (backend):** Python modules, tests, sample data, dependency metadata, and root
  documentation (`README.md`, `METHODOLOGY.md`, `CONTRIBUTING.md`, `WEEKLY_RESULTS.md`).
- **Dashboard owner:** edits only `docs/` and the published dashboard.
- Review the changed file list before committing. Leave git commits and pushes to the owner.
- Coordinate before either side changes the JSON contract (`contract.py`). One file per mode,
  all required keys present, `schema_version` 1.

## Data and secrets

- Never commit credentials, account IDs, raw bars, or raw broker output.
- Backend working data stays in `data/` (gitignored).
- Backend hands over sanitized exports under `data/`; the dashboard owner commits them under
  `docs/data/`. Publish derived metrics and simulated/paper trade summaries only.
- Copy `.env.example` values into your local shell environment. Do not create a tracked
  `.env`.

## Checks before a pull request

Run from the repo root with no credentials set:

```bash
python trade.py --csv sample_data/spy_sample.csv
python -B -m unittest discover -s tests -v
```

All tests must pass without network access or broker keys. Paper and forward broker paths
use mocked tests; live paper smoke checks are manual only.

## Suggested bounded issues

1. **Stale-data test coverage for paper and forward runs**
   - Scope: add tests for `paper.check_data_freshness`, the stale-data refusal in `paper.py`,
     and the stale-data decision path in `forward.py`.
   - Acceptance: covers stale bar, missing CSV bar, fresh bar, and `--allow-stale` override
     paths; all tests run offline.
2. **Holiday and half-day calendar tests**
   - Scope: extend `latest_completed_session` tests for market holidays, half-day closes
     (13:00 New York time), and weekends.
   - Acceptance: before close, at close, and after close cases are asserted for normal days,
     half days, and holiday gaps.
3. **Fresh-clone setup and paper onboarding documentation**
   - Scope: add a short quickstart that covers a fresh clone, running the demo, fetching SPY
     bars, and setting the two Alpaca paper environment variables.
   - Acceptance: a new contributor can run the demo and full test suite from a clean clone
     without reading any other file.
