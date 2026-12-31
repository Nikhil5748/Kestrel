# STRAT.md — Kestrel Strategy Research

**Desk:** Kestrel Quantitative Research  
**Date:** 2026-12-29  
**Status:** Research memo only. No strategy code was changed. Not investment advice.  
**Later refresh:** `FORWARD_RESEARCH.md` (31 Dec 2026) rechecks the Forward paper plan against SPY total return and the cash-account SPY/SSO mix. The live v1 bot is still unchanged.  
**Mandate:** Beat the S&P 500 total return after costs, and maximize long-run compounding without hiding tail risk.

> **Desk verdict.** The current 20/50-day moving-average rule (`v1`) is not a market-beating strategy. It is a reduced-risk timing overlay. In the app's own test it returned **+14.16%** while SPY returned **+71.41%** (price only) from 2022-03-11 to 2026-12-28. Even after adding dividends to SPY, the gap remains large.
>
> Our research tested trend, momentum, mean reversion, multi-asset rotation, and leverage. The only path that beat SPY in the long research replay was **levered trend exposure in risk-on regimes**, with a hard leverage cap. We recommend **Kestrel v2 "KET-1.5"**: hold **1.5x SPY exposure** when 12-month absolute momentum is positive, and hold cash otherwise. It requires a mandate change, because the current app allows neither leverage nor a leveraged ETF. Without that change, we should not claim Kestrel can beat SPY in a rising market.

## Follow-up replay, 30 Dec 2026

This follow-up asks a narrower question: should the bot trade every day, and which rule made the most money if a larger loss is acceptable?

**Replay rules.** Yahoo Finance SPY daily prices, $10,000 starting cash, signal from the prior close, fill at the next open, whole shares. No trading costs, dividends, or taxes. Levered results charge 1.5% a year on borrowed cash. A position change means a switch between cash and invested. The live bot was not changed.

### 11 Mar 2022 to 30 Dec 2026

| Rule | Return | Profit | Worst drop | Position changes | Days invested |
|---|---:|---:|---:|---:|---:|
| Buy and hold SPY | +69.3% | +$6,934 | 22.4% | 1 | 100% |
| Current 20/50 rule | +14.2% | +$1,416 | 22.0% | 22 | 68% |
| Follow yesterday | +4.8% | +$475 | 22.9% | 594 | 54% |
| Fade yesterday | +59.5% | +$5,950 | 16.0% | 593 | 46% |
| 12-month momentum, 1x, monthly | +68.0% | +$6,796 | 19.0% | 3 | 77% |
| **12-month momentum, 1.5x, monthly** | **+104.6%** | **+$10,464** | **27.3%** | **3** | **77%** |
| 12-month momentum, 2x, monthly | +148.0% | +$14,800 | 35.4% | 3 | 77% |
| Always 1.5x SPY | +104.5% | +$10,445 | 32.8% | 1 | 100% |

The current 20/50 result matches the app's published historical test: +14.16%, 22 fills, 22.01% worst drop, through 28 Dec 2026. This replay runs through 30 Dec 2026.

### 2 Jan 2008 to 30 Dec 2026

| Rule | Return | Profit | Worst drop | Position changes |
|---|---:|---:|---:|---:|
| Buy and hold SPY | +403% | +$40,344 | 53.0% | 1 |
| Current 20/50 rule | +151% | +$15,093 | 29.3% | 96 |
| Follow yesterday | +30% | +$2,961 | 51.9% | 2,408 |
| Fade yesterday | +257% | +$25,684 | 23.0% | 2,407 |
| **12-month momentum, 1.5x, monthly** | **+466%** | **+$46,627** | **48.9%** | **17** |
| 12-month momentum, 2x, monthly | +700% | +$69,961 | 63.2% | 17 |
| Always 2x SPY | +1,004% | +$100,366 | 80.5% | 1 |

### What this adds

- Trading every day did not make the most money. Following yesterday's direction finished at +4.8% from March 2022. Fading yesterday did better and still trailed buy and hold.
- The 1.5x monthly rule is still the recommended next step if the goal is higher profit and a larger loss is acceptable. It beat buy and hold in both windows. It checks once a month. It does not trade every day.
- The 2x version made more in both windows. From 2008 its worst drop was 63.2%, deeper than buy and hold's 53.0%.
- Always holding 2x made the most money in the long window and had the worst drop, 80.5%.
- These are historical replays, not a forecast. The paper bot still trades v1.

---

## 1. Why v1 loses

The app result is clear:

| Metric, 2022-03-11 to 2026-12-28 | v1 (20/50) | SPY buy and hold |
|---|---:|---:|
| Return | +14.16% | +71.41% (price only) |
| SPY total return, same dates | — | +84.4% (dividends included) |
| Max drawdown | 22.01% | about 22.1% |
| Size of drawdown | Lower | Higher |
| Fills | 22 | 1 |
| Leverage | 0x | 1x |

v1 does what a 20/50 crossover usually does:

- It reacts late after a low.
- It sells late after a high.
- It gets chopped in sideways markets.
- It sits in cash during part of strong recoveries.
- It does not earn SPY dividends.

That is why its volatility is lower, but its return is far lower. v1 is a **risk control**, not an **alpha engine**.

---

## 2. What it actually takes to beat the market

For a portfolio with exposure $\beta$ to SPY:

$$
E[R_p] - r_f \approx \beta (E[R_{SPY}] - r_f) + \alpha - \text{costs} - \text{taxes}
$$

For v1, $\beta \le 1$ and $\alpha \approx 0$. So in a rising market, v1 **must** lose to SPY unless its timing adds real alpha. Daily moving-average timing on one index rarely does.

There are only four honest ways to beat SPY:

1. **Take more beta when the odds are good.** That means leverage in risk-on periods.
2. **Add real alpha.** Better selection, faster execution, options, market making, or short-term signals.
3. **Diversify return streams.** Trend, carry, value, and cross-asset momentum can raise risk-adjusted return, but usually lower absolute return in a bull market.
4. **Exploit a structural edge.** Latency, order flow, niche markets, or access. A daily SPY indicator does not have that edge.

Citadel and Jane Street do not beat the market with one moving average. They run many small edges, manage risk by desk, and control leverage every day. We should copy the discipline, not the fantasy.

**No formula guarantees a market-beating return.** Anyone who promises one is selling something.

---

## 3. Quant toolkit: the formulas we tested

Let $C_t$ be the adjusted close on day $t$. Adjusted close matters because SPY pays dividends.

### 3.1 Trend and momentum

Simple moving average:

$$
SMA_n(t) = \frac{1}{n}\sum_{i=0}^{n-1} C_{t-i}
$$

Rate of change over $h$ days:

$$
ROC_h(t) = \frac{C_t}{C_{t-h}} - 1
$$

12-month absolute momentum:

$$
M_{12}(t) = \frac{C_t}{C_{t-252}} - 1
$$

Risk-on when $M_{12}(t) > 0$.

Classic 12-1 momentum (skip the latest month to reduce short-term reversal noise, used in multi-asset tests):

$$
M_{12-1}(t) = \frac{C_{t-21}}{C_{t-252}} - 1
$$

Moving-average crossover:

$$
\text{Long if } SMA_{20}(t) > SMA_{50}(t)
$$

Donchian breakout:

$$
\text{Long if } C_t > \max(C_{t-N}, \ldots, C_{t-1})
$$

### 3.2 Risk and position size

Realized annualized volatility, using daily log or simple returns $r_i$:

$$
\hat{\sigma}_t = \sqrt{252}\sqrt{\frac{1}{n-1}\sum_{i=0}^{n-1}(r_{t-i}-\bar r)^2}
$$

Inverse-volatility weight for asset $i$:

$$
w_i = \frac{1/\hat{\sigma}_i}{\sum_j 1/\hat{\sigma}_j}
$$

Volatility-target weight:

$$
w_t = \min\left(L_{\max}, \frac{\sigma_{\text{target}}}{\hat{\sigma}_t}\right)
$$

$L_{\max}$ is the hard leverage cap.

Kelly fraction for continuous returns:

$$
f^* = \frac{\mu - r_f}{\sigma^2}
$$

Kelly is a ceiling, not a target. Estimation error is large. Use a fraction of Kelly, not full Kelly.

### 3.3 Performance measures

Compound annual growth rate:

$$
CAGR = \left(\frac{V_T}{V_0}\right)^{252/T} - 1
$$

Sharpe ratio, assuming zero risk-free rate for simplicity:

$$
SR = \frac{\overline{r}}{\sigma_r}\sqrt{252}
$$

Maximum drawdown:

$$
MDD = \max_{t}\left(\frac{\text{peak}_t - V_t}{\text{peak}_t}\right)
$$

Calmar ratio:

$$
Calmar = \frac{CAGR}{MDD}
$$

A strategy with higher return and lower drawdown must win on both. A strategy that only cuts risk is not a market-beater.

### 3.4 Overfitting controls

We tested many rules. That raises the chance that the winner is luck. Before live money:

- Use a held-out period that was not used for selection.
- Use walk-forward testing.
- Compute the Deflated Sharpe Ratio.
- Estimate the Probability of Backtest Overfitting (PBO).
- Demand a t-statistic above 3 for a new signal, not above 2.
- Stress costs and borrow rates.
- Count every variant tested.

---

## 4. Research replay

**Data:** Yahoo Finance daily chart data, adjusted for dividends and splits.  
**Universe:** SPY, SHY, IEF, GLD, DBC, TLT, EFA, VNQ.  
**Period:** 2007-01-03 to 2026-12-28. Signals start after a 252-day warm-up, so the main test starts 2008-01-03.  
**Execution:** signal from completed data, rebalance at the next open.  
**Costs:** 2 bp one-way for SPY, 5 bp for other ETFs, 1.5% per year financing on borrowed exposure.  
**Tax:** excluded. Cash yield: excluded.  
**Benchmark:** SPY buy and hold total return over the same dates.

### 4.1 Main results, 2008-01-03 to 2026-12-28

| Strategy | Total return | CAGR | Volatility | Max drawdown | Sharpe | Excess vs SPY |
|---|---:|---:|---:|---:|---:|---:|
| SPY buy and hold | 619.7% | 11.0% | 19.8% | 51.9% | 0.56 | — |
| v1: 20/50, 1x | 233.0% | 6.6% | 12.1% | 28.0% | 0.54 | -386.7 pp |
| 200-day SMA, 1x monthly | 368.9% | 8.5% | 12.5% | 25.7% | 0.68 | -250.8 pp |
| 200-day SMA, 1.5x monthly | 710.0% | 11.7% | 18.8% | 36.7% | 0.62 | +90.4 pp |
| 50/200 cross, 1.5x monthly | 844.2% | 12.6% | 21.5% | 47.1% | 0.58 | +224.5 pp |
| **12-month momentum, 1.5x monthly** | **1069.8%** | **13.9%** | **22.8%** | **47.1%** | **0.61** | **+450.1 pp** |
| 12-month momentum, 2.0x monthly | 1876.9% | 17.1% | 30.4% | 58.4% | 0.56 | +1257.2 pp |
| 200-day SMA + 12m momentum, 1.5x | 620.7% | 11.0% | 18.1% | 32.8% | 0.61 | +1.0 pp |
| SPY/SHY dual momentum | 539.0% | 10.3% | 15.2% | 33.7% | 0.68 | -80.6 pp |
| Classic 4-asset momentum | 267.8% | 7.1% | 12.9% | 37.2% | 0.55 | -351.9 pp |

"pp" means percentage points of total return over the full period. It is not annual excess return.

### 4.2 What the table says

1. **Every 1x long-only timing rule lost to SPY in total return.** Some had better Sharpe and much smaller drawdowns, but not better absolute return. If the goal is "beat SPY," a 1x timing rule is the wrong tool.
2. **Leverage plus trend was the only tested path that beat SPY.** The 1.5x 12-month rule returned 1069.8% against 619.7% for SPY, with a smaller maximum drawdown: 47.1% against 51.9%. That is a real improvement in this sample, not a guarantee.
3. **The 2x version made more money and took much more risk.** 58.4% maximum drawdown is above SPY's 51.9%. It is not suitable for money that cannot be halved.
4. **Multi-asset momentum did not beat SPY in absolute return.** It improved diversification and Sharpe in some variants, but cash and bond exposure create drag in a US bull market. It is an overlay, not the main engine.
5. **Adding a 200-day filter to 12-month momentum removed most of the excess return.** More filters are not automatically better.

### 4.3 The result is not uniform across regimes

Monthly 12-month momentum at 1.5x:

| Period | KET-1.5 return | SPY total return | KET-1.5 max drawdown | SPY max drawdown |
|---|---:|---:|---:|---:|
| 2008-2012, financial crisis | +66.6% | +9.6% | 27.5% | 51.9% |
| 2013-2019, bull market | +144.5% | +154.6% | 28.0% | 19.3% |
| 2020-2021, COVID cycle | +43.0% | +51.5% | 47.1% | 33.7% |
| 2022-2026, inflation and recovery | +92.8% | +65.8% | 27.2% | 24.5% |

The strategy wins in crises and in the 2022-2026 period. It **loses in calm bull markets and in sharp V-shaped recoveries**. That is the cost of trend following: it pays for crash protection with lag.

In the 2022-03-11 to 2026-12-28 window used by the app, the monthly 1.5x rule shows +108.1% versus +84.4% for SPY total return, with a 27.2% maximum drawdown versus 22.1%. This is a model replay, not live performance.

### 4.4 Important limitations

- Only one country and one main index. That is a thin sample.
- The 12-month monthly rule had only **11 signal switches** in 19 years. Few independent bets means weak statistical power.
- The backtest assumes no taxes. Monthly switching can create short-term gains.
- Financing is assumed at 1.5% per year. Higher rates reduce the edge.
- Using a 2x leveraged ETF adds expense ratio, daily-reset effects, and tracking error.
- We tested many variants. The winner may be partly luck. That is why the deployment gates below are strict.

---

## 5. Recommended strategy: Kestrel v2 "KET-1.5"

### 5.1 Rule

At each month-end close $t$:

1. Compute 12-month absolute momentum:

   $$
   M_{12}(t) = \frac{C_t}{C_{t-252}} - 1
   $$

2. If $M_{12}(t) > 0$, set target SPY exposure to **1.5x**.
3. If $M_{12}(t) \le 0$, set target SPY exposure to **0x** and hold cash or T-bills.
4. Rebalance at the **first market open after the month-end signal**.
5. Do not trade between rebalance dates except for a margin breach or a corporate action.
6. Use adjusted total-return data for the signal and for the benchmark.

No discretionary override. No extra indicators until the rule is forward-tested.

### 5.2 How to get 1.5x without a margin account

Three implementation options, in order of practicality:

- **Listed leveraged ETF:** hold 50% SPY and 50% SSO (SSO is a 2x daily S&P 500 ETF). This gives about 1.5x daily exposure in a cash account. Rebalance monthly or when the mix drifts by more than 5 percentage points.
- **Margin account:** hold SPY at 1.5x gross exposure using margin. Confirm margin terms, maintenance requirements, and borrow cost.
- **Futures:** hold E-mini S&P 500 futures at 1.5x notional, with quarterly roll. This is the institutional version, but it adds operational risk.

The current Kestrel app supports only long SPY with no leverage. It **cannot** run KET-1.5 as written. That is a mandate and engineering change, not a parameter tweak.

### 5.3 Risk limits

- Hard gross exposure cap: **1.5x**. No exceptions.
- No shorting. No options. No intraday trading. No single-stock concentration.
- Keep enough cash or margin cushion to survive a one-day gap lower of at least 20% in SPY.
- If drawdown from peak exceeds **35%**, stop new leverage and review the program. Do not add leverage to recover losses.
- If realized 20-day volatility exceeds **40%**, no new leverage until it falls below 30%. This is a risk control; our tests show it is not a free return boost.
- Review monthly. Re-underwrite the edge every quarter.

### 5.4 Aggressive and defensive versions

| Version | Rule | Use case | Research result, 2008-2026 |
|---|---|---|---:|
| **KET-1.5** (recommended) | 12m momentum, 1.5x / cash, monthly | Core growth program with a high risk budget | 13.9% CAGR, 47.1% max drawdown |
| KET-2.0 (aggressive) | 12m momentum, 2.0x / cash, monthly | Only risk capital that can survive a 60% drawdown | 17.1% CAGR, 58.4% max drawdown |
| KET-1.0 / 200SMA (defensive) | 200-day SMA, 1.0x / cash, monthly | If leverage is forbidden | 8.5% CAGR, 25.7% max drawdown; still lags SPY absolute return |

If the answer to leverage is **no**, then the honest goal changes. Use the defensive rule to reduce drawdowns. Do not call it a market-beater.

---

## 6. Expected output

### 6.1 What the dashboard should show in a normal five-year sample

These are planning ranges, not forecasts. They assume total returns, modeled costs, and no taxes.

| Output | KET-1.5 expected range | KET-2.0 expected range |
|---|---:|---:|
| Total return over five years | +80% to +120% | +110% to +160% |
| CAGR | 10% to 17% | 12% to 21% |
| Annual volatility | 20% to 24% | 26% to 32% |
| Maximum drawdown | 25% to 40% | 40% to 60% |
| Fills | 4 to 8 | 4 to 8 |
| Months in cash | 10% to 25% | 10% to 25% |
| Excess vs SPY total return | 0 to +4 pp per year | -2 to +7 pp per year |

The five-year replay from 2022-03-11 sits near the top of this range because it includes the 2022 bear market. A calm bull market would likely land near the bottom, or below it.

### 6.2 Scenario table

| Scenario | KET-1.5 CAGR | KET-1.5 max drawdown | Relative to SPY |
|---|---:|---:|---|
| Deep bear market, like 2008 | +5% to +12% | 25% to 35% | Likely beats by a wide margin |
| Sideways, choppy market | -3% to +4% | 20% to 30% | Roughly flat, may lag |
| Strong V-shaped recovery | +10% to +18% | 35% to 47% | Likely lags in the first year |
| Long calm bull market | +10% to +15% | 15% to 28% | Likely lags SPY |
| Full 10-year cycle | +9% to +14% | 30% to 45% | Coin flip to modest edge |

**The real promise is not "higher return every year."** It is: capture most of the long-run equity premium, cut the worst equity drawdowns, and use modest leverage in good regimes so the long-run result can exceed SPY. Some years will look bad. In 2020-2021 the 1.5x rule lagged SPY by 8.6 pp. A caller who judges after one year will fire the desk at the wrong moment.

### 6.3 What would make us stop

Stop or cut exposure if any of these happen:

- Live return over 24 months is more than 8 pp per year below the model.
- Realized drawdown exceeds 35%.
- Borrow cost rises enough to take more than 2 pp per year from expected return.
- Tracking error against the model exceeds 5 pp per year.
- The live signal switches differ from the model because of data or execution errors.
- After-tax return is below SPY total return over a full cycle.

---

## 7. Validation plan before real money

We should not put real money on KET-1.5 because one backtest looks good.

1. **Extend the sample.** Test 1970-2026 using S&P 500 total return and index futures, plus international indices. Trend is stronger evidence when it works across many markets, not just one.
2. **Lock the rule.** Write the exact signal and rebalance rule before looking at the final holdout.
3. **Walk-forward test.** Fit nothing, or fit only the leverage cap, on rolling windows. Report every year.
4. **Run a final holdout.** Use at least 10 years that were not used to pick the rule.
5. **Stress costs.** Double and triple commissions, slippage, and borrow cost.
6. **Test taxes.** Compare after-tax results in a taxable account. Monthly switching can erase the edge.
7. **Run 10,000 Monte Carlo paths** with fat tails, gaps, and volatility clustering. Include a -20% one-day SPY gap.
8. **Trade paper for 6 to 12 months.** Use the actual instrument: SSO or margin. Compare fills, tracking, and borrow cost.
9. **Set a small live pilot.** Start at 25% of target size. Scale only after the pilot matches the model within tolerance.
10. **Post the scorecard monthly.** Return, SPY total return, drawdown, leverage, borrow cost, and any rule breach.

Minimum evidence bar: t-statistic above 3, Deflated Sharpe above 1.0, PBO below 20%, and positive excess return after tax and realistic costs.

---

## 8. Rejected ideas and why

| Idea | Verdict | Reason |
|---|---|---|
| Daily 20/50 SMA, 1x | Retire as alpha | Lost to SPY in the app window and in the 19-year replay. Too much lag and whipsaw. |
| 200-day SMA, 1x | Keep only as defensive | Lower drawdown and better Sharpe, but lower absolute return than SPY. |
| RSI(2) buy-the-dip | Not for this app | Short-term mean reversion is sensitive to gaps and costs. Needs intraday execution and many trades. |
| Donchian breakout | Reject as primary | High whipsaw in SPY; weak result in quick tests. |
| Multi-asset trend rotation | Keep as future overlay | Can improve Sharpe and crisis protection, but lowers absolute return in a US bull market. |
| Shorting SPY | Reject for this app | Unlimited loss, borrow cost, and no current support. |
| Selling options for income | Reject for this app | Collects small premiums and hides a large left tail. Not a cash-account retail strategy. |
| "AI predicts the next candle" | Reject | No proven edge, high overfitting risk, and no execution advantage. |
| High-frequency market making | Out of scope | That is where Jane Street and Citadel earn their edge. We do not have the latency, order flow, or infrastructure. |

---

## 9. Final recommendation

1. **Stop treating v1 as an alpha strategy.** Keep it as a baseline and a risk-control comparison.
2. **Adopt KET-1.5 as the research candidate** for the next stage. It is simple, has few parameters, and beat SPY in the long replay with a lower maximum drawdown.
3. **Ask for the leverage mandate.** Without leverage or a listed leveraged ETF, no tested long-only SPY timing rule beat SPY in total return.
4. **Run the validation plan first.** One 19-year backtest with 11 switches is evidence, not proof.
5. **Report total return and after-tax return.** Do not compare a price-only benchmark with a dividend-paying strategy, or the other way around.
6. **Do not add more indicators until the core rule is validated.** Complexity is how overfitting gets in.

The desk view: **the edge is not a magic formula. It is trend + risk budget + leverage discipline + honest benchmarking.** That is a repeatable process. A 20/50 crossover is not.

---

## 10. References

- Moskowitz, T. J., Ooi, Y. H., & Pedersen, L. H. (2012). "Time Series Momentum." *Journal of Financial Economics*, 104(2), 228-250.
- Hurst, B., Ooi, Y. H., & Pedersen, L. H. (2017). "A Century of Evidence on Trend-Following Investing." *Journal of Portfolio Management*, 44(1), 15-29.
- Faber, M. T. (2007). "A Quantitative Approach to Tactical Asset Allocation." *Journal of Wealth Management*, 9(4), 69-79.
- Antonacci, G. (2014). *Dual Momentum Investing*. McGraw-Hill.
- Jegadeesh, N., & Titman, S. (1993). "Returns to Buying Winners and Selling Losers." *Journal of Finance*, 48(1), 65-91.
- Asness, C. S., Moskowitz, T. J., & Pedersen, L. H. (2013). "Value and Momentum Everywhere." *Journal of Finance*, 68(3), 929-985.
- Moreira, A., & Muir, T. (2017). "Volatility-Managed Portfolios." *Journal of Finance*, 72(4), 1611-1644.
- Harvey, C. R., Hoyle, E., Korgaonkar, R., Rattray, S., Sargaison, M., & Van Hemert, O. (2018). "The Impact of Volatility Targeting." *Journal of Portfolio Management*, 45(1), 14-33.
- Kelly, J. L. (1956). "A New Interpretation of Information Rate." *Bell System Technical Journal*, 35(4), 917-926.
- Lo, A. W. (2004). "The Adaptive Markets Hypothesis." *Journal of Portfolio Management*, 30(5), 15-29.
- Bailey, D. H., & Lopez de Prado, M. (2014). "The Deflated Sharpe Ratio." *Journal of Portfolio Management*, 40(5), 94-107.
- Bailey, D. H., Borwein, J. M., Lopez de Prado, M., & Zhu, Q. J. (2017). "The Probability of Backtest Overfitting." *Journal of Computational Finance*, 20(4), 39-69.
- Harvey, C. R., Liu, Y., & Zhu, H. (2016). "...and the Cross-Section of Expected Returns." *Review of Financial Studies*, 29(1), 5-68.
- S&P Dow Jones Indices. *SPIVA U.S. Scorecard* (annual).

---

## Appendix A: Reproducibility notes

- The research replay used daily bars from 2007-01-03 to 2026-12-28. The last incomplete session was excluded.
- Adjusted closes include dividends and splits. Adjusted opens were scaled by the same adjustment factor.
- The app's 2022-2026 comparison is price-only for both v1 and SPY, so the repo numbers and the total-return research numbers are not directly interchangeable.
- v1 remains unchanged in `strategy.py`. This memo does not implement KET-1.5.
- Before any implementation, decide the instrument: SSO + SPY, margin SPY, or futures. Each has different costs and risks.
