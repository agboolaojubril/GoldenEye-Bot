from __future__ import annotations

from datetime import date

from risk.streaks import daily_consecutive_losses


def test_streak_counts_only_consecutive_same_day_losses() -> None:
    today = date(2026, 12, 22)
    closed = (
        (today, -5.0),
        (today, -3.0),
        (today, 2.0),
        (today, -1.0),
    )

    assert daily_consecutive_losses(closed, today) == 2


def test_streak_resets_at_day_boundary() -> None:
    today = date(2026, 12, 22)
    closed = (
        (date(2026, 12, 21), -7.0),
        (date(2026, 12, 21), -4.0),
        (date(2026, 12, 21), -2.0),
    )

    assert daily_consecutive_losses(closed, today) == 0
