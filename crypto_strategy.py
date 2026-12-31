"""Bitcoin rule for the Crypto ventures paper run.

Hold Bitcoin when the latest completed 5-minute close is above the close from
15 minutes earlier. Otherwise hold cash.
"""

from __future__ import annotations

from typing import Sequence

LOOKBACK_BARS = 3
LOOKBACK_DAYS = LOOKBACK_BARS
STRATEGY_VERSION = "btc2"


def target_position(closes: Sequence[float]) -> bool | None:
    """Return True to hold Bitcoin, False to hold cash, or None if history is short."""
    if len(closes) <= LOOKBACK_BARS:
        return None
    return bool(closes[-1] > closes[-1 - LOOKBACK_BARS])
