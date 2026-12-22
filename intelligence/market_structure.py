from __future__ import annotations

from connection.market_data import Candle
from intelligence.models import (
    Direction,
    StructureEvent,
    StructureKind,
    TrendDirection,
    TrendSnapshot,
)
from intelligence.trend_analysis import direction_from_swings


def detect_structure_events(
    candles: tuple[Candle, ...], trend: TrendSnapshot
) -> tuple[StructureEvent, ...]:
    events: list[StructureEvent] = []
    last_high_reference = None
    last_low_reference = None
    high_broken = False
    low_broken = False

    for index, candle in enumerate(candles):
        highs = tuple(point for point in trend.swing_highs if point.index < index)
        lows = tuple(point for point in trend.swing_lows if point.index < index)
        if not highs or not lows:
            continue

        reference_high = highs[-1]
        reference_low = lows[-1]
        if reference_high is not last_high_reference:
            last_high_reference = reference_high
            high_broken = False
        if reference_low is not last_low_reference:
            last_low_reference = reference_low
            low_broken = False

        context = direction_from_swings(highs, lows)

        if not high_broken and candle.close > reference_high.price:
            bullish_continuation = context is not TrendDirection.BEARISH
            kind = StructureKind.BOS if bullish_continuation else StructureKind.CHOCH
            events.append(
                StructureEvent(
                    kind=kind,
                    direction=Direction.BULLISH,
                    index=index,
                    time=candle.time,
                    level=reference_high.price,
                    level_time=reference_high.time,
                )
            )
            high_broken = True

        if not low_broken and candle.close < reference_low.price:
            bearish_continuation = context is not TrendDirection.BULLISH
            kind = StructureKind.BOS if bearish_continuation else StructureKind.CHOCH
            events.append(
                StructureEvent(
                    kind=kind,
                    direction=Direction.BEARISH,
                    index=index,
                    time=candle.time,
                    level=reference_low.price,
                    level_time=reference_low.time,
                )
            )
            low_broken = True

    return tuple(events)
