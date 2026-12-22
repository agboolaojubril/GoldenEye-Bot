from __future__ import annotations

from intelligence.models import TrendDirection
from intelligence.trend_analysis import analyse_trend, find_swings
from tests.intelligence_helpers import make_candle, trend_series


def test_swing_points_are_found_with_one_bar_window() -> None:
    swings = find_swings(trend_series(), left=1, right=1)
    assert [(point.index, point.kind.value) for point in swings] == [
        (1, "HIGH"),
        (1, "LOW"),
        (3, "HIGH"),
        (3, "LOW"),
        (5, "HIGH"),
        (6, "LOW"),
    ]


def test_bullish_trend_requires_rising_highs_and_lows() -> None:
    trend = analyse_trend(trend_series(), left=1, right=1)
    assert trend.direction is TrendDirection.BULLISH
    assert trend.higher_highs == 2
    assert trend.lower_lows == 0


def test_bearish_trend_is_detected() -> None:
    highs = [20, 18, 19, 16, 17, 14, 15, 12]
    lows = [18, 16, 17, 14, 15, 12, 13, 10]
    candles = tuple(
        make_candle(index, high=high, low=low, open_price=high - 0.2, close=low + 0.2)
        for index, (high, low) in enumerate(zip(highs, lows))
    )
    trend = analyse_trend(candles, left=1, right=1)
    assert trend.direction is TrendDirection.BEARISH


def test_short_series_produces_ranging_trend() -> None:
    trend = analyse_trend((make_candle(0, high=10, low=9, open_price=9.5, close=9.8),))
    assert trend.direction is TrendDirection.RANGING
