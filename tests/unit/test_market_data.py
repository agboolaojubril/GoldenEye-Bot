from __future__ import annotations

import pytest

from connection.market_data import (
    TIMEFRAME_CONSTANTS,
    Candle,
    MarketData,
    MarketDataError,
    Tick,
    validate_candles,
    validate_tick,
)


def candle(time: int, open_price: float = 100.0) -> Candle:
    return Candle(time, open_price, open_price + 2, open_price - 1, open_price + 1, 10, 15, 0)


def test_expected_timeframes_are_mapped() -> None:
    assert set(TIMEFRAME_CONSTANTS) == {"D1", "H4", "H1", "M15", "M5"}


def test_valid_candles_pass_validation() -> None:
    candles = (candle(100), candle(200))
    assert validate_candles(candles, "XAUUSD", "H1") == candles


def test_empty_candles_are_rejected() -> None:
    with pytest.raises(MarketDataError):
        validate_candles((), "XAUUSD", "H1")


def test_duplicate_and_unordered_candles_are_rejected() -> None:
    with pytest.raises(MarketDataError):
        validate_candles((candle(200), candle(100)), "XAUUSD", "H1")
    with pytest.raises(MarketDataError):
        validate_candles((candle(100), candle(100)), "XAUUSD", "H1")


def test_inconsistent_ohlc_is_rejected() -> None:
    broken = Candle(100, 10.0, 8.0, 9.0, 10.0, 1, 1, 0)
    with pytest.raises(MarketDataError):
        validate_candles((broken,), "XAUUSD", "H1")


def test_tick_validation_and_derived_values() -> None:
    tick = validate_tick(Tick(100, 10.0, 10.2, 0.0, 0.0), "XAUUSD")
    assert tick.mid == pytest.approx(10.1)
    assert tick.spread_price == pytest.approx(0.2)
    with pytest.raises(MarketDataError):
        validate_tick(Tick(100, 10.2, 10.0, 0.0, 0.0), "XAUUSD")


def test_stale_tick_is_detected() -> None:
    old = Tick(100, 10.0, 10.2, 0.0, 0.0)
    assert old.age_seconds(200.0) == 100.0


def test_unsupported_timeframe_is_rejected() -> None:
    with pytest.raises(MarketDataError):
        MarketData._timeframe("W1")
