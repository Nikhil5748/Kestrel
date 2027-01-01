"""Strategy signals for the Kestrel trading bot.

`target_position` is the historical v1 rule. `momentum_target` is the Forward
paper rule: risk-on when the latest adjusted close is above the adjusted close
from 252 sessions earlier.
"""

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


KET15_VERSION = "ket15"
MOMENTUM_LOOKBACK = 252
DRIFT_LIMIT = 0.05


def momentum_target(adjusted_closes: Sequence[float], lookback: int = MOMENTUM_LOOKBACK) -> bool | None:
    """Return True when the latest adjusted close is above the close `lookback` sessions earlier.

    Needs `lookback + 1` closes. An equal close is not risk-on.
    """
    if lookback < 1:
        raise ValueError("lookback must be positive")
    if len(adjusted_closes) < lookback + 1:
        return None
    return bool(adjusted_closes[-1] > adjusted_closes[-1 - lookback])
