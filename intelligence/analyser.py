from __future__ import annotations

from config.strategy_config import TIMEFRAMES
from connection.market_data import Candle
from connection.market_data_engine import DataHealthReport, MarketDataEngine
from intelligence.fair_value_gaps import detect_fvgs
from intelligence.displacement import detect_displacements
from intelligence.liquidity import (
    equal_levels_from_trend,
    previous_day_levels,
    previous_week_levels,
    sweep_events,
)
from intelligence.market_structure import detect_structure_events
from intelligence.models import IntelligenceReport, LiquidityLevel, TimeframeIntelligence
from intelligence.order_blocks import detect_order_blocks
from intelligence.session_behaviour import analyse_sessions
from intelligence.trend_analysis import analyse_trend
from intelligence.volatility import volatility_snapshot


def confirmed_candles(candles: tuple[Candle, ...]) -> tuple[Candle, ...]:
    return candles[:-1]


class IntelligenceAnalyser:
    def __init__(
        self,
        engine: MarketDataEngine,
        symbol: str,
        tolerance_atr_ratio: float = 0.1,
        minimum_tolerance_price: float = 0.05,
    ) -> None:
        self.engine = engine
        self.symbol = symbol
        self.tolerance_atr_ratio = tolerance_atr_ratio
        self.minimum_tolerance_price = minimum_tolerance_price
        self.health_reports: dict[str, DataHealthReport] = {}

    def analyse(self) -> IntelligenceReport:
        self.health_reports = {}
        for timeframe in TIMEFRAMES:
            self.health_reports[timeframe] = self.engine.require_reliable(
                self.symbol, timeframe
            )

        daily = confirmed_candles(self.engine.stored_candles(self.symbol, "D1", limit=500))
        higher_levels = previous_day_levels(daily) + previous_week_levels(daily)
        reports: dict[str, TimeframeIntelligence] = {}

        for timeframe in TIMEFRAMES:
            candles = confirmed_candles(
                self.engine.stored_candles(self.symbol, timeframe, limit=500)
            )
            volatility = volatility_snapshot(candles)
            tolerance = max(
                volatility.latest_atr * self.tolerance_atr_ratio,
                self.minimum_tolerance_price,
            )
            trend = analyse_trend(candles)
            structure = detect_structure_events(candles, trend)
            equal_levels = equal_levels_from_trend(
                trend.swing_highs, trend.swing_lows, tolerance
            )
            relevant_levels: tuple[LiquidityLevel, ...] = equal_levels + higher_levels
            displacements = detect_displacements(candles, volatility.atr)
            reports[timeframe] = TimeframeIntelligence(
                timeframe=timeframe,
                candles=candles,
                trend=trend,
                structure=structure,
                equal_levels=equal_levels,
                sweeps=sweep_events(candles, relevant_levels),
                fair_value_gaps=detect_fvgs(candles),
                displacements=displacements,
                order_blocks=detect_order_blocks(candles, displacements),
                volatility=volatility,
                sessions=analyse_sessions(candles),
            )

        return IntelligenceReport(
            symbol=self.symbol,
            higher_timeframe_levels=higher_levels,
            timeframes=reports,
        )
