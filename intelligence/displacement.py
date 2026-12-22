from __future__ import annotations

from connection.market_data import Candle
from intelligence.models import Direction, Displacement

DEFAULT_DISPLACEMENT_MULTIPLIER = 1.5
DEFAULT_CLOSE_POSITION_LIMIT = 0.25


def detect_displacements(
    candles: tuple[Candle, ...],
    atr: tuple[float | None, ...],
    multiplier: float = DEFAULT_DISPLACEMENT_MULTIPLIER,
    close_position_limit: float = DEFAULT_CLOSE_POSITION_LIMIT,
) -> tuple[Displacement, ...]:
    results: list[Displacement] = []
    for index, candle in enumerate(candles):
        atr_value = atr[index] if index < len(atr) else None
        span = candle.high - candle.low
        if atr_value is None or atr_value <= 0 or span <= 0:
            continue
        body_range = abs(candle.close - candle.open)
        if body_range < multiplier * atr_value:
            continue
        direction = Direction.BULLISH if candle.close > candle.open else Direction.BEARISH
        close_position = (
            (candle.high - candle.close) / span
            if direction is Direction.BULLISH
            else (candle.close - candle.low) / span
        )
        if close_position > close_position_limit:
            continue
        results.append(
            Displacement(
                direction=direction,
                index=index,
                time=candle.time,
                body_range=body_range,
                atr_ratio=body_range / atr_value,
                close_position=close_position,
            )
        )
    return tuple(results)
