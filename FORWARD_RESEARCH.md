# Forward paper research: a plan to pursue a large lead over the S&P 500

**Date:** 31 December 2026  
**Status:** The Forward paper bot now runs this monthly rule. The historical backtest stays on v1. Not investment advice.  
**Algorithm:** `THE_ALGORITHM.md`  
**Question:** Using Kestrel's own recorded results, what forward-paper plan has the best measured chance of greatly outperforming the S&P 500?

> **Verdict.** The current 20/50-day rule cannot be the outperformance plan. In the published historical test it returned **+14.16%** while SPY returned **+71.41%** from 11 Mar 2022 to 28 Dec 2026. The two forward-paper sessions so far are not evidence either way. No 1x rule in this refresh beat SPY by a wide margin. The only tested plan that did, in both the recent window and the 2008–2026 window, was **monthly 12-month momentum at about 1.5x exposure**. That result is a historical replay, not a forecast, and it needs a paper account that can hold more than plain SPY.

## 1. What the recorded results already show

### Published historical test

From `docs/data/historical_backtest.json` and `METHODOLOGY.md`:

| Result, 11 Mar 2022 to 28 Dec 2026 | Value |
|---|---:|
| Strategy | v1, 20/50-day average, SPY or cash |
| Strategy return | +14.16% |
| SPY buy-and-hold return, price only | +71.41% |
| Strategy max drawdown | 22.01% |
| Fills | 22 |
| Starting cash | $10,000 |

v1 finished about **57 percentage points** behind SPY. Its worst drop was almost the same as buy and hold. The rule reduced time in the market. It did not produce a higher return.

This refresh reproduced that published result on the same dates: +14.16%, 22 fills, 22.01% worst drop, ending equity $11,415.99.

### Forward paper so far

From `docs/data/forward_paper.json` and `run/forward_state.json`, updated 31 Dec 2026 at 15:51 UTC:

| Forward paper | Value |
|---|---:|
| Start | 30 Dec 2026 |
| Latest saved session | 31 Dec 2026 |
| Strategy return | +0.165% |
| Benchmark return | −0.866% |
| Strategy equity | $10,016.50 |
| Max drawdown | 0.002% |
| Fills | 2 |

Day 1 was a one-day exception: the bot bought SPY and sold it before the close. That result stays in the record and is not a v1 result. On 31 Dec, v1's target was flat, so the bot made no trade and held cash.

Two sessions cannot show whether a rule beats the S&P 500. The historical record is the evidence that matters for choosing a plan.

As of the 30 Dec 2026 close, v1 was still flat. SPY's 20-day average was not above its 50-day average. The last published v1 fill was the 6 Nov 2026 sale.

## 2. How this refresh was measured

- Prices: Yahoo Finance daily SPY and SSO bars, including adjusted closes.
- Last completed session used: **30 Dec 2026**. The 31 Dec session was still open when the bars were fetched, so that unfinished bar was excluded.
- Starting cash: $10,000.
- Signal: completed closes only. Fill: next session's open.
- Whole shares. Leftover cash stays in cash.
- Decision comparison: SPY buy and hold with dividends reinvested. A price-only comparison understates the benchmark, especially over 2008–2026.
- While a strategy holds SPY, the replay uses adjusted prices so dividends are included. Cash earns nothing.
- The 1.5x margin replay charges **1.5% a year** on borrowed cash.
- The cash-account replay holds half SPY and half SSO when risk-on. SSO is a 2x daily S&P 500 fund, so that mix is about 1.5x exposure without borrowing. The preferred version rebalances the mix only when the SPY weight drifts more than 5 percentage points from 50%. Costs of 5 basis points per fill are included in the recommended cash-account figures.
- Raw bars are not stored in this repository.

Windows:

1. **Recent window:** 11 Mar 2022 to 30 Dec 2026. This is the dashboard history, extended by two sessions.
2. **Long window:** 2 Jan 2008 to 30 Dec 2026. This includes the 2008 crash.

The 12-month rule was already the candidate in the 29 Dec research memo. This refresh is a check against later prices and against SPY total return. It is not a fresh untouched holdout. The unused test is the forward paper period that has only just started.

## 3. Replay results

### Recent window, dividends included

11 Mar 2022 to 30 Dec 2026.

| Rule | Return | Profit from $10,000 | Worst drop |
|---|---:|---:|---:|
| SPY buy and hold, dividends reinvested | +78.98% | +$7,898 | 21.30% |
| Current 20/50 rule, dividends while held | +19.22% | +$1,922 | 21.43% |
| 12-month momentum, 1x, monthly | +77.36% | +$7,736 | 18.47% |
| 12-month momentum, 1.5x, monthly, 1.5% financing | +125.60% | +$12,560 | 27.18% |
| Half SPY and half SSO, monthly momentum, 5 bp, 5-point drift | +101.71% | +$10,171 | 26.91% |
| Always half SPY and half SSO, monthly reset | +99.75% | +$9,975 | 32.30% |
| 12-month momentum, 2x, monthly | +180.76% | +$18,076 | 35.11% |

Price-only figures, for comparison with the dashboard: SPY buy and hold +69.34%, v1 +14.16%.

### Long window, dividends included

2 Jan 2008 to 30 Dec 2026.

| Rule | Return | Profit from $10,000 | Worst drop |
|---|---:|---:|---:|
| SPY buy and hold, dividends reinvested | +600.80% | +$60,080 | 51.68% |
| Current 20/50 rule, dividends while held | +215.03% | +$21,503 | 28.27% |
| 12-month momentum, 1x, monthly | +472.88% | +$47,288 | 33.54% |
| 12-month momentum, 1.5x, monthly, 1.5% financing | +987.93% | +$98,793 | 48.12% |
| Half SPY and half SSO, monthly momentum, 5 bp, 5-point drift | +812.37% | +$81,237 | 47.40% |
| Always half SPY and half SSO, monthly reset | +935.57% | +$93,557 | 69.82% |
| 12-month momentum, 2x, monthly | +1,793.94% | +$179,394 | 61.11% |

### What the tables say

1. **Keeping v1 will not greatly outperform the S&P 500.** It lost to SPY in the published test, in the dividend comparison, and in the long window.
2. **A 1x timing rule did not greatly outperform either.** Monthly 12-month momentum at 1x nearly matched SPY in the recent window and finished well behind SPY total return from 2008.
3. **The large historical lead came from about 1.5x exposure while the 12-month trend was positive.** In the recent window the cash-account version finished **22.7 percentage points** ahead of SPY total return. The margin version finished **46.6 percentage points** ahead. From 2008 the cash-account version finished **211.6 percentage points** ahead, and the margin version finished **387.1 percentage points** ahead.
4. **That lead is not a yearly promise.** The cash-account rule beat SPY total return in 2008–2012 and in 2022–2026. It lagged in 2013–2019 and in 2020–2021.
5. **Always holding 1.5x made a similar or higher return in these windows, and a much worse crash.** From 2008 its worst drop was about 70%. The monthly cash filter is what kept the long-window worst drop near SPY's, and slightly smaller.
6. **2x made more money and broke the loss limit.** From 2008 its worst drop was 61.11%, deeper than SPY's 51.68%.
7. **Trading every day is the wrong tool.** In the earlier price-only replay through 30 Dec 2026, following yesterday's direction returned +4.8% from March 2022. Fading yesterday returned +59.5% and still trailed buy and hold. Both needed hundreds of trades.

### When the cash-account rule led or lagged

Returns below are from the first saved mark in the period to the last mark in the period. They are not full-window totals.

| Period | Cash-account rule | SPY dividends reinvested |
|---|---:|---:|
| 2022, from 11 Mar | −2.27% | −7.19% |
| 2023–2024 | +61.53% | +55.76% |
| 2025–2026, through 30 Dec | +31.96% | +26.90% |
| 2008–2012 | +53.40% | +9.52% |
| 2013–2019 | +136.84% | +152.41% |
| 2020–2021 | +40.51% | +50.85% |
| 2022–2026 | +71.60% | +63.20% |

The margin 1.5x rule showed the same pattern: ahead in the crisis and in 2022–2026, behind in the calm bull market and in the COVID rebound.

## 4. The plan

### Keep the current forward record intact

The live Forward paper run stays on v1. Its start date, fills, and daily marks are the locked baseline. Do not rewrite that record to insert a new rule.

### Candidate for a separate paper track

If the goal is a large lead over the S&P 500, the research candidate is:

1. On the last completed session of each month, compare SPY's adjusted close with its adjusted close 252 sessions earlier.
2. If SPY is higher than it was 12 months earlier, hold about **1.5x** S&P 500 exposure.
3. If SPY is not higher, hold **cash**.
4. Trade at the next session's open. Do not trade between those monthly checks, except to repair the mix.
5. Score the result against SPY with dividends reinvested.

As of the 30 Dec 2026 close, that 12-month check was positive: SPY closed at 729.61, above the 29 Dec 2025 close of 687.85. A new track started from that signal would begin invested. That is the current reading, not a prediction.

### How a cash paper account can hold 1.5x

The current Forward paper bot can hold SPY or cash. It cannot borrow, and it cannot buy SSO. The cash-account version of the plan is:

- Risk-on: half the account in SPY and half in SSO.
- Risk-off: sell both and hold cash.
- After a risk-on month, leave the mix alone unless the SPY share of the account drifts more than 5 percentage points away from 50%.
- Do not reset the mix every month. In the long window, a monthly reset with 10 bp costs fell to +534%, behind SPY total return. The 5-point drift rule with 5 bp costs stayed ahead at +812%.

A margin version can hold SPY at 1.5x and produced the higher replay return. It also depends on borrow cost. At 5% financing, the recent-window margin replay still returned +109.91%, and the long-window replay returned +730.33%. Both stayed ahead of SPY total return in this sample. Paper buying power is not the same as a tested margin setup, so the cash-account mix is the version that matches a no-borrow paper account.

### Risk limits for that track

- Hard cap: about 1.5x. No 2x version.
- No shorts, no options, no daily flipping.
- If the account falls more than **35%** from its peak, stop adding exposure and review the track.
- If the live signal or fills differ from the written rule, stop and fix the record before continuing.
- Compare with SPY total return, not with a price-only benchmark.

### How to judge it

Do not judge this plan after a few sessions, or after one strong month. The historical lead came from multi-year windows, and the same rule lagged for years at a time.

A useful forward check is:

- After each month, record the rule's return, SPY total return, drawdown, and whether the account was in the mix or in cash.
- After 12 months, report the gap. A lead or a lag that small is still noise.
- Treat 24 months as the first serious check, and a full market cycle as the real check.
- Stop the claim of outperformance if the live result trails the replay by a wide margin, or if the drawdown breaks the 35% review line.

## 5. What this plan does not claim

- It does not claim the next forward-paper month, quarter, or year will beat the S&P 500.
- It does not claim v1 will catch up.
- It does not turn the two saved forward sessions into a performance record.
- It does not change the live bot. Running the candidate requires a separate paper track and a mandate that allows SSO, or margin.
- Historical outperformance can shrink or reverse. Leverage also makes a bad year worse. The recent-window cash-account worst drop was 26.91%, larger than SPY's 21.30%.

The optimal plan supported by these results is therefore narrow: leave the v1 forward record running as the baseline, and if a large lead over the S&P 500 is the goal, forward-test the monthly 1.5x momentum rule on its own paper track, scored against SPY total return, with the loss limit written down before the first trade.
