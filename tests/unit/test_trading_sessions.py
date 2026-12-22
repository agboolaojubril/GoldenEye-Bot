from __future__ import annotations

from datetime import datetime, timezone

import pytest

from connection.market_data import Candle
from connection.trading_sessions import (
    DataQualityError,
    expected_max_age_seconds,
    is_within_trading_week,
    missing_candle_times,
)


def server_epoch(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> int:
    return int(datetime(year, month, day, hour, minute, tzinfo=timezone.utc).timestamp())


def hourly(start: int, count: int) -> tuple[Candle, ...]:
    return tuple(
        Candle(start + index * 3600, 100.0, 101.0, 99.0, 100.5, 1, 15, 0)
        for index in range(count)
    )


def test_weekend_is_outside_trading_week() -> None:
    assert is_within_trading_week(datetime(2026, 12, 21, 9, tzinfo=timezone.utc)) is True
    assert is_within_trading_week(datetime(2026, 12, 25, 9, tzinfo=timezone.utc)) is False
    assert is_within_trading_week(datetime(2026, 12, 26, 9, tzinfo=timezone.utc)) is False
    assert is_within_trading_week(datetime(2026, 12, 27, 9, tzinfo=timezone.utc)) is False
    with pytest.raises(DataQualityError):
        is_within_trading_week(datetime(2026, 12, 21, 9))


def test_regular_hourly_series_has_no_missing_candles() -> None:
    assert missing_candle_times(hourly(server_epoch(2026, 12, 21, 8), 5), "H1") == ()


def test_midweek_gap_is_detected() -> None:
    candles = hourly(server_epoch(2026, 12, 21, 8), 3) + hourly(server_epoch(2026, 12, 21, 13), 2)
    missing = missing_candle_times(candles, "H1")
    assert missing == (
        server_epoch(2026, 12, 21, 11),
        server_epoch(2026, 12, 21, 12),
    )


def test_weekend_gap_is_not_reported_as_missing() -> None:
    candles = (
        Candle(server_epoch(2026, 12, 25, 23), 100, 101, 99, 100, 1, 15, 0),
        Candle(server_epoch(2026, 12, 28, 0), 100, 101, 99, 100, 1, 15, 0),
    )
    assert missing_candle_times(candles, "H1") == ()


def test_daily_break_is_outside_trading_week() -> None:
    assert is_within_trading_week(datetime(2026, 12, 21, 23, tzinfo=timezone.utc)) is False
    assert is_within_trading_week(datetime(2026, 12, 21, 22, tzinfo=timezone.utc)) is True
    candles = (
        Candle(server_epoch(2026, 12, 21, 22), 100, 101, 99, 100, 1, 15, 0),
        Candle(server_epoch(2026, 12, 22, 1), 100, 101, 99, 100, 1, 15, 0),
    )
    assert missing_candle_times(candles, "H1") == ()


def test_early_close_hour_is_outside_trading_week() -> None:
    assert is_within_trading_week(datetime(2026, 11, 26, 19, tzinfo=timezone.utc)) is True
    assert is_within_trading_week(datetime(2026, 11, 26, 20, tzinfo=timezone.utc)) is False
    candles = (
        Candle(server_epoch(2026, 11, 26, 19), 100, 101, 99, 100, 1, 15, 0),
        Candle(server_epoch(2026, 11, 27, 1), 100, 101, 99, 100, 1, 15, 0),
    )
    assert missing_candle_times(candles, "H1") == ()


def test_unsupported_timeframe_is_rejected() -> None:
    with pytest.raises(DataQualityError):
        missing_candle_times(hourly(100, 2), "W1")


def test_expected_max_age_scales_with_timeframe() -> None:
    assert expected_max_age_seconds("M5") == 900
    assert expected_max_age_seconds("H1") == 10800
    assert expected_max_age_seconds("D1") == 259200
