from __future__ import annotations

from intelligence.models import TradingSession, VolatilityRegime
from intelligence.session_behaviour import analyse_sessions, session_of
from intelligence.volatility import true_ranges, volatility_snapshot, wilder_atr
from tests.intelligence_helpers import make_candle


def test_true_ranges_include_previous_close_gaps() -> None:
    candles = (
        make_candle(0, high=101, low=99, open_price=100, close=100),
        make_candle(1, high=103, low=100, open_price=100, close=102),
        make_candle(2, high=104, low=102, open_price=102, close=103),
    )
    assert true_ranges(candles) == (2.0, 3.0, 2.0)
    assert wilder_atr(candles, period=2) == (None, 2.5, 2.25)


def test_volatility_snapshot_reports_latest_atr() -> None:
    candles = tuple(
        make_candle(index, high=101 + index, low=99, open_price=100, close=100 + index)
        for index in range(20)
    )
    snapshot = volatility_snapshot(candles, period=14)
    assert snapshot.latest_atr > 0
    assert snapshot.regime in set(VolatilityRegime)
    assert 0 <= snapshot.percentile <= 1


def test_sessions_are_derived_from_broker_hour() -> None:
    candles = (
        make_candle(0, high=10, low=9, open_price=9.5, close=9.8, hour=5),
        make_candle(1, high=11, low=10, open_price=10.2, close=10.8, hour=10),
        make_candle(2, high=12, low=11, open_price=11.2, close=11.9, hour=15),
        make_candle(3, high=9, low=8, open_price=8.5, close=8.2, hour=23),
    )
    assert [session_of(candle) for candle in candles] == [
        TradingSession.ASIA,
        TradingSession.LONDON,
        TradingSession.NEW_YORK,
        TradingSession.CLOSED,
    ]
    stats = analyse_sessions(candles)
    assert [item.session for item in stats] == [
        TradingSession.ASIA,
        TradingSession.LONDON,
        TradingSession.NEW_YORK,
    ]
    assert stats[0].candles == 1
    assert stats[1].bullish_candles == 1
