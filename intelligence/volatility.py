from __future__ import annotations

from connection.market_data import Candle
from intelligence.models import VolatilityRegime, VolatilitySnapshot

DEFAULT_ATR_PERIOD = 14
DEFAULT_LOOKBACK = 100


def true_ranges(candles: tuple[Candle, ...]) -> tuple[float, ...]:
    ranges: list[float] = []
    for index, candle in enumerate(candles):
        if index == 0:
            ranges.append(candle.high - candle.low)
            continue
        previous_close = candles[index - 1].close
        ranges.append(
            max(
                candle.high - candle.low,
                abs(candle.high - previous_close),
                abs(candle.low - previous_close),
            )
        )
    return tuple(ranges)


def wilder_atr(
    candles: tuple[Candle, ...], period: int = DEFAULT_ATR_PERIOD
) -> tuple[float | None, ...]:
    if period < 1:
        raise ValueError("ATR period must be positive")
    ranges = true_ranges(candles)
    if len(ranges) < period:
        return tuple(None for _ in candles)
    values: list[float | None] = [None] * (period - 1)
    values.append(sum(ranges[:period]) / period)
    for index in range(period, len(ranges)):
        values.append((values[-1] * (period - 1) + ranges[index]) / period)
    return tuple(values)


def volatility_snapshot(
    candles: tuple[Candle, ...],
    period: int = DEFAULT_ATR_PERIOD,
    lookback: int = DEFAULT_LOOKBACK,
) -> VolatilitySnapshot:
    atr = wilder_atr(candles, period)
    known = tuple(value for value in atr if value is not None)
    if not known:
        return VolatilitySnapshot(atr=atr, latest_atr=0.0, regime=VolatilityRegime.NORMAL, percentile=0.5)
    latest = known[-1]
    sample = known[-lookback:]
    percentile = sum(value <= latest for value in sample) / len(sample)
    if percentile < 0.25:
        regime = VolatilityRegime.LOW
    elif percentile > 0.75:
        regime = VolatilityRegime.HIGH
    else:
        regime = VolatilityRegime.NORMAL
    return VolatilitySnapshot(atr=atr, latest_atr=latest, regime=regime, percentile=percentile)
