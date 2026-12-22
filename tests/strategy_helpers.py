from __future__ import annotations

from intelligence.models import (
    Direction,
    Displacement,
    FairValueGap,
    IntelligenceReport,
    LiquidityKind,
    LiquidityLevel,
    OrderBlock,
    SessionStats,
    StructureEvent,
    StructureKind,
    SweepEvent,
    SweepKind,
    SwingKind,
    SwingPoint,
    TimeframeIntelligence,
    TradingSession,
    TrendDirection,
    TrendSnapshot,
    VolatilityRegime,
    VolatilitySnapshot,
)
from tests.intelligence_helpers import make_candle


def make_timeframe(
    timeframe: str,
    direction: Direction,
    entry: float,
    *,
    structure: tuple[StructureEvent, ...] | None = None,
    sweeps: tuple[SweepEvent, ...] | None = None,
    fair_value_gaps: tuple[FairValueGap, ...] | None = None,
    displacements: tuple[Displacement, ...] | None = None,
    order_blocks: tuple[OrderBlock, ...] | None = None,
    equal_levels: tuple[LiquidityLevel, ...] | None = None,
    trend: TrendSnapshot | None = None,
    regime: VolatilityRegime = VolatilityRegime.NORMAL,
) -> TimeframeIntelligence:
    direction = Direction(direction)
    candle = make_candle(0, high=entry + 1, low=entry - 1, open_price=entry, close=entry)
    if trend is None:
        if direction is Direction.BULLISH:
            trend = TrendSnapshot(
                direction=TrendDirection.BULLISH,
                swing_highs=(),
                swing_lows=(
                    SwingPoint(0, candle.time, entry - 8, SwingKind.LOW),
                ),
                higher_highs=2,
                lower_lows=0,
            )
        else:
            trend = TrendSnapshot(
                direction=TrendDirection.BEARISH,
                swing_highs=(
                    SwingPoint(0, candle.time, entry + 8, SwingKind.HIGH),
                ),
                swing_lows=(),
                higher_highs=0,
                lower_lows=2,
            )
    if structure is None:
        structure = (
            StructureEvent(
                kind=StructureKind.BOS,
                direction=direction,
                index=0,
                time=candle.time,
                level=entry - 2 if direction is Direction.BULLISH else entry + 2,
                level_time=candle.time,
            ),
        )
    if sweeps is None:
        sweeps = (
            SweepEvent(
                kind=SweepKind.SELL_SIDE if direction is Direction.BULLISH else SweepKind.BUY_SIDE,
                index=0,
                time=candle.time,
                level=entry - 3 if direction is Direction.BULLISH else entry + 3,
                source=LiquidityKind.EQUAL_LOWS if direction is Direction.BULLISH else LiquidityKind.EQUAL_HIGHS,
            ),
        )
    if fair_value_gaps is None:
        fair_value_gaps = (
            FairValueGap(
                direction=direction,
                index=0,
                time=candle.time,
                top=entry - 1 if direction is Direction.BULLISH else entry + 1,
                bottom=entry - 2 if direction is Direction.BULLISH else entry + 2,
                mitigated=False,
                mitigation_index=None,
            ),
        )
    if displacements is None:
        displacements = (
            Displacement(
                direction=direction,
                index=0,
                time=candle.time,
                body_range=5,
                atr_ratio=2.5,
                close_position=0.1,
            ),
        )
    if order_blocks is None:
        order_blocks = (
            OrderBlock(
                direction=direction,
                index=0,
                time=candle.time,
                top=entry - 2 if direction is Direction.BULLISH else entry + 3,
                bottom=entry - 3 if direction is Direction.BULLISH else entry + 2,
                mitigated=False,
                mitigation_index=None,
            ),
        )
    if equal_levels is None:
        equal_levels = (
            LiquidityLevel(
                kind=LiquidityKind.EQUAL_HIGHS if direction is Direction.BULLISH else LiquidityKind.EQUAL_LOWS,
                price=entry + 20 if direction is Direction.BULLISH else entry - 20,
                touches=2,
                indices=(0, 1),
                time=candle.time,
            ),
        )
    return TimeframeIntelligence(
        timeframe=timeframe,
        candles=(candle,),
        trend=trend,
        structure=structure,
        equal_levels=equal_levels,
        sweeps=sweeps,
        fair_value_gaps=fair_value_gaps,
        displacements=displacements,
        order_blocks=order_blocks,
        volatility=VolatilitySnapshot(
            atr=(2.0, 2.0),
            latest_atr=2.0,
            regime=regime,
            percentile=0.5,
        ),
        sessions=(
            SessionStats(
                session=TradingSession.LONDON,
                candles=1,
                total_range=2.0,
                average_range=2.0,
                bullish_candles=1,
                bearish_candles=0,
                net_range=1.0,
            ),
        ),
    )


def make_report(direction: Direction, entry: float) -> IntelligenceReport:
    direction = Direction(direction)
    bias = TrendDirection.BULLISH if direction is Direction.BULLISH else TrendDirection.BEARISH
    higher = make_timeframe("D1", direction, entry)
    higher = make_timeframe("D1", direction, entry, trend=_trend(bias, entry, higher))
    setup = make_timeframe("H1", direction, entry)
    m15 = make_timeframe("M15", direction, entry)
    m5 = make_timeframe("M5", direction, entry)
    return IntelligenceReport(
        symbol="XAUUSD",
        higher_timeframe_levels=setup.equal_levels,
        timeframes={
            "D1": higher,
            "H4": make_timeframe("H4", direction, entry, trend=_trend(bias, entry, higher)),
            "H1": setup,
            "M15": m15,
            "M5": m5,
        },
    )


def _trend(bias: TrendDirection, entry: float, source: TimeframeIntelligence) -> TrendSnapshot:
    return TrendSnapshot(
        direction=bias,
        swing_highs=source.trend.swing_highs,
        swing_lows=source.trend.swing_lows,
        higher_highs=2 if bias is TrendDirection.BULLISH else 0,
        lower_lows=0 if bias is TrendDirection.BULLISH else 2,
    )
