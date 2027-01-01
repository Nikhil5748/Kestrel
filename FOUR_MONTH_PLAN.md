# Four-month plan: from paper results to a real decision

**Dates:** January 2027 through April 2027  
**Status:** Plan only. Not investment advice. No real money is authorized by this file.  
**Live rule:** `THE_ALGORITHM.md` (`ket15`) on the Forward paper account.

This plan is for a long-term project. The question for these four months is whether Kestrel can follow one written rule, measure it honestly, and decide if any real money should ever be used. The goal is to find out. It is not a forecast that the account will earn a living.

Four months of paper results cannot prove a strategy. They can show whether the bot matches the rule, whether the costs and fills are real, and whether the account is behaving like the replay. That is the work.

## What is already running

- Forward paper uses the monthly rule. If SPY is above its adjusted close from 252 sessions earlier, the account holds half SPY and half SSO. Otherwise it holds cash.
- The historical backtest stays on the old 20/50 rule, as the baseline.
- Crypto ventures is a separate paper account. It is not part of this real-money decision.
- The Forward paper record starts 30 Dec 2026. The first `ket15` session is the next open market day after this plan.

## Rules for the four months

1. Leave `ket15` unchanged while it is being forward-tested. A new idea does not replace it in the middle of the test.
2. Keep paper trading and any later real-money account separate from research experiments.
3. Score every month against SPY buy and hold with dividends. Do not score against a price-only benchmark.
4. Write down the return, the SPY return, the drawdown, the fills, and whether the account was in the mix or in cash.
5. Do not add leverage above about 1.5x, shorts, options, or daily trading.
6. Do not use money that is needed for rent, school, debt, or emergencies.
7. A profit in one month is not permission to increase size.

## Month 1: January 2027 — prove the bot follows the rule

The first job is mechanical.

- Confirm the first open session applies the December month-end signal.
- Confirm risk-on buys both SPY and SSO, and that the buys stay inside cash.
- Confirm a later session does not flip the monthly decision because of one day's move.
- Confirm the dashboard, the saved fills, and the paper account agree.
- Record any missed session, rejected order, or stale-data day.

January is a pass if the bot did what the written rule says. January profit or loss is not the test.

## Month 2: February 2027 — measure tracking, not stories

Compare the paper account with a hand replay of the same rule.

- Same signal date.
- Same risk-on or cash decision.
- Fills close to the next open, allowing for the 2% buy limit.
- Mix near half SPY and half SSO while risk-on.
- Drawdown recorded from the account peak.

Also start a research log for new algorithms. Each idea gets a written rule before any result is viewed. Ideas stay off the live Forward paper account.

February is a pass if the live paper result can be explained by the rule, the fills, and the market. An unexplained gap means the bot is not ready for a larger test.

## Month 3: March 2027 — test one new algorithm on paper only

Pick at most one new candidate. Write the rule, the data, the costs, and the stop line before running it.

A candidate must beat a simple comparison after costs:

- SPY buy and hold, dividends included.
- The current `ket15` paper account over the same dates.
- A 1x version of the same signal, so extra return is not just extra exposure.

Run the candidate on historical data first, including 2008 through 2026. Then paper-trade it on a separate record. Do not replace `ket15` because one replay looks better.

March is a pass if the new idea is fully specified and the comparison is written down, including the periods where it lost.

## Month 4: April 2027 — decide, do not drift

At the end of April, write one decision:

- **Stay on paper.** The bot works, but four months is too short, the rule lagged, or the tracking was messy.
- **Continue paper for another quarter.** The mechanics passed, and the result is still too small to judge.
- **Consider a tiny real-money pilot.** Only if every gate below is true.

No decision means stay on paper.

## Gates before any real money

All of these must be true. Missing one gate means no real money.

1. The paper bot followed `ket15` with no unexplained trades for the whole test.
2. Every fill and every monthly decision is in the saved record.
3. The paper result is within a stated tolerance of the hand replay. A suggested tolerance is 2 percentage points of return, unless a fill limit explains the gap.
4. Drawdown stayed inside the 35% review line.
5. The rule is still the same rule that started the test.
6. Taxes, account type, and the ability to buy SPY and SSO are understood before the first real order.
7. The real-money amount is small enough that a 35% loss would be disappointing and not damaging.
8. The pilot has its own written stop: if the account falls 35% from its peak, or if a live fill does not match the rule, stop and review.

Even if every gate passes, the first real-money step is a pilot, not a full account. Paper fills are not live fills.

## What earning would actually require

A long-term project can be worth doing even if it does not become income. To earn from it later, the record would need more than four months:

- A rule that was written before the test.
- Forward results, not only a replay.
- Costs, taxes, and bad months included.
- A loss limit that was obeyed.
- A result that still holds after the easy explanation, which is that extra exposure made extra return.

If the four-month record only shows that 1.5x exposure rose when the market rose, that is not yet an edge.

## Scorecard

Copy one block each month into the project notes.

```markdown
### Month ending YYYY-MM-DD

- Rule: ket15
- Monthly decision: risk-on or cash
- Strategy return:
- SPY total return:
- Excess:
- Max drawdown:
- Fills:
- Missed sessions or rule breaks:
- Replay gap:
- Decision for next month: stay on paper
```

## What this plan will not do

- It will not put real money on the current paper account.
- It will not treat January through April as proof of income.
- It will not change the live rule because a few weeks look good or bad.
- It will not use the crypto paper account as evidence for the S&P 500 plan.

The useful outcome of these four months is a clean record and a written decision. If that record is honest, the project can continue. If it is not, more algorithms will not fix it.
