from __future__ import annotations

from intelligence.market_structure import detect_structure_events
from intelligence.models import Direction, StructureKind
from intelligence.trend_analysis import analyse_trend
from tests.intelligence_helpers import make_candle, trend_series


def test_bos_is_emitted_when_bullish_close_breaks_swing_high() -> None:
    candles = trend_series()
    trend = analyse_trend(candles, left=1, right=1)
    events = detect_structure_events(candles, trend)
    assert len(events) == 3
    assert events[-1].kind is StructureKind.BOS
    assert events[-1].direction is Direction.BULLISH
    assert events[-1].index == 7
    assert events[-1].level == 16.0
    assert events[-1].level_time == candles[5].time


def test_choch_is_emitted_when_bearish_close_breaks_swing_low() -> None:
    candles = trend_series() + (
        make_candle(8, high=9.0, low=7.0, open_price=8.0, close=7.0),
    )
    trend = analyse_trend(candles, left=1, right=1)
    events = detect_structure_events(candles, trend)
    assert events[-1].kind is StructureKind.CHOCH
    assert events[-1].direction is Direction.BEARISH
    assert events[-1].level == 11.5


def test_same_level_is_not_broken_twice() -> None:
    candles = trend_series() + (
        make_candle(8, high=18.0, low=16.5, open_price=17.0, close=17.5),
    )
    trend = analyse_trend(candles, left=1, right=1)
    events = detect_structure_events(candles, trend)
    assert sum(event.direction is Direction.BULLISH for event in events) == 3
