"""Bitcoin rule for the Crypto ventures paper run.

Hold Bitcoin when the latest completed daily close is above the close 30 days
earlier. Otherwise hold cash. The lookback uses completed days only.
"""

from __future__ import annotations

from typing import Sequence

LOOKBACK_DAYS = 30
STRATEGY_VERSION = "btc1"


def target_position(closes: Sequence[float]) -> bool | None:
    """Return True to hold Bitcoin, False to hold cash, or None if history is short."""
    if len(closes) <= LOOKBACK_DAYS:
        return None
    return bool(closes[-1] > closes[-1 - LOOKBACK_DAYS])
