from __future__ import annotations

from connection.market_data import Candle
from intelligence.models import SwingKind, SwingPoint, TrendDirection, TrendSnapshot


def find_swings(
    candles: tuple[Candle, ...], left: int = 2, right: int = 2
) -> tuple[SwingPoint, ...]:
    if left < 1 or right < 1:
        raise ValueError("Swing window sides must be at least 1")
    if len(candles) < left + right + 1:
        return ()
    points: list[SwingPoint] = []
    for index in range(left, len(candles) - right):
        before = candles[index - left : index]
        after = candles[index + 1 : index + right + 1]
        if candles[index].high > max(item.high for item in before) and candles[index].high > max(
            item.high for item in after
        ):
            points.append(
                SwingPoint(index, candles[index].time, candles[index].high, SwingKind.HIGH)
            )
        if candles[index].low < min(item.low for item in before) and candles[index].low < min(
            item.low for item in after
        ):
            points.append(
                SwingPoint(index, candles[index].time, candles[index].low, SwingKind.LOW)
            )
    return tuple(sorted(points, key=lambda point: (point.index, point.kind.value)))


def direction_from_swings(
    swing_highs: tuple[SwingPoint, ...], swing_lows: tuple[SwingPoint, ...]
) -> TrendDirection:
    if len(swing_highs) < 2 or len(swing_lows) < 2:
        return TrendDirection.RANGING
    high_rising = swing_highs[-2].price < swing_highs[-1].price
    low_rising = swing_lows[-2].price < swing_lows[-1].price
    high_falling = swing_highs[-2].price > swing_highs[-1].price
    low_falling = swing_lows[-2].price > swing_lows[-1].price
    if high_rising and low_rising:
        return TrendDirection.BULLISH
    if high_falling and low_falling:
        return TrendDirection.BEARISH
    return TrendDirection.RANGING


def _consecutive_moves(points: tuple[SwingPoint, ...], rising: bool) -> int:
    count = 0
    for previous, following in zip(reversed(points), reversed(points[:-1])):
        if rising and previous.price > following.price:
            count += 1
        elif not rising and previous.price < following.price:
            count += 1
        else:
            break
    return count


def analyse_trend(
    candles: tuple[Candle, ...], left: int = 2, right: int = 2
) -> TrendSnapshot:
    points = find_swings(candles, left, right)
    highs = tuple(point for point in points if point.kind is SwingKind.HIGH)
    lows = tuple(point for point in points if point.kind is SwingKind.LOW)
    return TrendSnapshot(
        direction=direction_from_swings(highs, lows),
        swing_highs=highs,
        swing_lows=lows,
        higher_highs=_consecutive_moves(highs, True),
        lower_lows=_consecutive_moves(lows, False),
    )
