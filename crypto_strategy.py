"""Bitcoin rule for the Crypto ventures paper run.

Hold Bitcoin when the latest completed daily close is above the close from
30 days earlier. Otherwise hold cash. The check can run often, but the
decision uses completed daily closes, so a few minutes of noise does not
flip the position.
"""

from __future__ import annotations

from typing import Sequence

LOOKBACK_BARS = 30
LOOKBACK_DAYS = LOOKBACK_BARS
STRATEGY_VERSION = "btc3"


def target_position(closes: Sequence[float]) -> bool | None:
    """Return True to hold Bitcoin, False to hold cash, or None if history is short."""
    if len(closes) <= LOOKBACK_BARS:
        return None
    return bool(closes[-1] > closes[-1 - LOOKBACK_BARS])
