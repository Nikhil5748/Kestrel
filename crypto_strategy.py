"""Bitcoin rules for the Crypto ventures paper run.

btc3 holds Bitcoin when the latest completed daily close is above the close
from 30 days earlier. The aggressive rule does the same comparison on
completed 5-minute closes, against the close from 15 minutes earlier, and
every check buys or sells.
"""

from __future__ import annotations

from typing import Sequence

LOOKBACK_BARS = 30
LOOKBACK_DAYS = LOOKBACK_BARS
STRATEGY_VERSION = "btc3"
DEFAULT_MODE = "btc3"
RULES = {
    "btc3": {"version": "btc3", "lookback": 30, "bars": "daily"},
    "aggressive": {"version": "aggressive", "lookback": 3, "bars": "5m"},
}


def rule_for(mode: str | None) -> dict[str, str | int]:
    """Return the rule settings for a saved mode. Unknown modes use btc3."""
    return RULES.get(mode or "", RULES[DEFAULT_MODE])


def target_position(closes: Sequence[float], lookback: int = LOOKBACK_BARS) -> bool | None:
    """Return True to hold Bitcoin, False to hold cash, or None if history is short."""
    if len(closes) <= lookback:
        return None
    return bool(closes[-1] > closes[-1 - lookback])
