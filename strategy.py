"""Moving-average strategy signal for the Kestrel trading bot prototype."""

from __future__ import annotations

from statistics import fmean
from typing import Sequence


def target_position(closes: Sequence[float]) -> bool | None:
    """Return the target position from a sequence of daily closes.

    The CLI passes closes through the previous bar only.

    - Fewer than 50 closes: return None (no target yet).
    - Average of the last 20 closes above the average of the last 50: True.
    - Otherwise (including equal averages): False.
    """
    if len(closes) < 50:
        return None
    last_50 = closes[-50:]
    last_20 = closes[-20:]
    return bool(fmean(last_20) > fmean(last_50))
