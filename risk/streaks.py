from __future__ import annotations

from datetime import date
from typing import Iterable


def daily_consecutive_losses(
    closed: Iterable[tuple[date, float]],
    today: date,
) -> int:
    streak = 0
    for trade_date, profit in closed:
        if trade_date != today or profit >= 0:
            break
        streak += 1
    return streak
