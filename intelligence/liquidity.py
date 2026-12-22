from __future__ import annotations

from datetime import datetime, timezone

from connection.market_data import Candle
from intelligence.models import (
    LiquidityKind,
    LiquidityLevel,
    SweepEvent,
    SweepKind,
    SwingKind,
    SwingPoint,
)

HIGH_LEVEL_KINDS = {
    LiquidityKind.EQUAL_HIGHS,
    LiquidityKind.PREVIOUS_DAY_HIGH,
    LiquidityKind.PREVIOUS_WEEK_HIGH,
}
LOW_LEVEL_KINDS = {
    LiquidityKind.EQUAL_LOWS,
    LiquidityKind.PREVIOUS_DAY_LOW,
    LiquidityKind.PREVIOUS_WEEK_LOW,
}


def find_equal_levels(
    points: tuple[SwingPoint, ...],
    kind: LiquidityKind,
    tolerance: float,
    min_touches: int = 2,
) -> tuple[LiquidityLevel, ...]:
    if tolerance <= 0:
        raise ValueError("Tolerance must be positive")
    ordered = sorted(points, key=lambda point: point.price)
    levels: list[LiquidityLevel] = []
    cluster: list[SwingPoint] = []

    def close_cluster() -> None:
        if len(cluster) >= min_touches:
            mean_price = sum(point.price for point in cluster) / len(cluster)
            levels.append(
                LiquidityLevel(
                    kind=kind,
                    price=mean_price,
                    touches=len(cluster),
                    indices=tuple(sorted(point.index for point in cluster)),
                    time=cluster[0].time,
                )
            )

    for point in ordered:
        if cluster and abs(point.price - sum(item.price for item in cluster) / len(cluster)) > tolerance:
            close_cluster()
            cluster = []
        cluster.append(point)
    close_cluster()
    return tuple(levels)


def sweep_events(
    candles: tuple[Candle, ...], levels: tuple[LiquidityLevel, ...]
) -> tuple[SweepEvent, ...]:
    sweeps: list[SweepEvent] = []
    for level in levels:
        for index, candle in enumerate(candles):
            if level.kind in HIGH_LEVEL_KINDS:
                if candle.high > level.price and candle.close < level.price:
                    sweeps.append(
                        SweepEvent(
                            kind=SweepKind.BUY_SIDE,
                            index=index,
                            time=candle.time,
                            level=level.price,
                            source=level.kind,
                        )
                    )
            elif level.kind in LOW_LEVEL_KINDS:
                if candle.low < level.price and candle.close > level.price:
                    sweeps.append(
                        SweepEvent(
                            kind=SweepKind.SELL_SIDE,
                            index=index,
                            time=candle.time,
                            level=level.price,
                            source=level.kind,
                        )
                    )
    return tuple(sorted(sweeps, key=lambda sweep: (sweep.index, sweep.source.value)))


def previous_day_levels(daily_candles: tuple[Candle, ...]) -> tuple[LiquidityLevel, ...]:
    if not daily_candles:
        return ()
    candle = daily_candles[-1]
    return (
        LiquidityLevel(
            kind=LiquidityKind.PREVIOUS_DAY_HIGH,
            price=candle.high,
            touches=1,
            indices=(len(daily_candles) - 1,),
            time=candle.time,
        ),
        LiquidityLevel(
            kind=LiquidityKind.PREVIOUS_DAY_LOW,
            price=candle.low,
            touches=1,
            indices=(len(daily_candles) - 1,),
            time=candle.time,
        ),
    )


def previous_week_levels(daily_candles: tuple[Candle, ...]) -> tuple[LiquidityLevel, ...]:
    if len(daily_candles) < 5:
        return ()
    weeks: dict[tuple[int, int], list[Candle]] = {}
    for index, candle in enumerate(daily_candles):
        moment = datetime.fromtimestamp(candle.time, tz=timezone.utc)
        iso = moment.isocalendar()
        weeks.setdefault((iso.year, iso.week), []).append(candle)
    if len(weeks) < 2:
        return ()
    completed_week = list(weeks.values())[-2]
    high_candle = max(completed_week, key=lambda item: item.high)
    low_candle = min(completed_week, key=lambda item: item.low)
    high_index = daily_candles.index(high_candle)
    low_index = daily_candles.index(low_candle)
    return (
        LiquidityLevel(
            kind=LiquidityKind.PREVIOUS_WEEK_HIGH,
            price=high_candle.high,
            touches=1,
            indices=(high_index,),
            time=high_candle.time,
        ),
        LiquidityLevel(
            kind=LiquidityKind.PREVIOUS_WEEK_LOW,
            price=low_candle.low,
            touches=1,
            indices=(low_index,),
            time=low_candle.time,
        ),
    )


def equal_levels_from_trend(
    swing_highs: tuple[SwingPoint, ...], swing_lows: tuple[SwingPoint, ...], tolerance: float
) -> tuple[LiquidityLevel, ...]:
    highs = find_equal_levels(
        tuple(point for point in swing_highs if point.kind is SwingKind.HIGH),
        LiquidityKind.EQUAL_HIGHS,
        tolerance,
    )
    lows = find_equal_levels(
        tuple(point for point in swing_lows if point.kind is SwingKind.LOW),
        LiquidityKind.EQUAL_LOWS,
        tolerance,
    )
    return highs + lows


def cluster_levels(
    levels: tuple[LiquidityLevel, ...], tolerance: float
) -> tuple[LiquidityLevel, ...]:
    ordered = sorted(levels, key=lambda level: level.price)
    clusters: list[list[LiquidityLevel]] = []
    for level in ordered:
        if clusters and abs(level.price - clusters[-1][-1].price) <= tolerance:
            clusters[-1].append(level)
        else:
            clusters.append([level])
    result: list[LiquidityLevel] = []
    for cluster in clusters:
        price = sum(item.price for item in cluster) / len(cluster)
        result.append(
            LiquidityLevel(
                kind=cluster[0].kind,
                price=price,
                touches=sum(item.touches for item in cluster),
                indices=tuple(sorted({index for item in cluster for index in item.indices})),
                time=min(item.time for item in cluster),
            )
        )
    return tuple(result)
