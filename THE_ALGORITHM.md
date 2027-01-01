# The Algorithm

**Name:** Kestrel 1.5  
**Use:** Forward paper  
**Live bot:** the weekday paper run uses this rule. The historical backtest stays on v1.  
**Research:** `FORWARD_RESEARCH.md`

This is the optimal rule from the 31 Dec 2026 replay. It is a paper-trading rule, not a promise that the next period will beat the S&P 500.

## Rule

Check once a month, on the last completed session.

1. Read SPY's adjusted close.
2. Read SPY's adjusted close from 252 sessions earlier.
3. If the latest close is higher, the target is **risk-on**.
4. If the latest close is not higher, the target is **cash**.
5. Trade at the next session's open.
6. Do not trade on other days, except to repair the mix.

## Position

The paper account cannot borrow. Hold the 1.5x exposure this way:

- **Risk-on:** half the account in SPY and half in SSO.
- **Cash:** sell SPY and SSO.
- While risk-on, leave the mix alone unless SPY's share of the account drifts more than 5 percentage points away from 50%. Then restore half and half.

Hard cap: about 1.5x. No 2x. No shorts. No daily trades.

## Score

Compare the account with SPY buy and hold, dividends reinvested.

Stop and review if the account falls more than 35% from its peak, or if a fill does not match this rule.

## Reading on 30 Dec 2026

SPY closed at 729.61. The close 252 sessions earlier, on 29 Dec 2025, was 687.85. The 12-month check was risk-on. That is the last completed reading, not a prediction.
