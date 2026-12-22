from __future__ import annotations

import os
from pathlib import Path

import pytest

from config.strategy_config import TIMEFRAMES
from connection.market_data import MarketData
from connection.market_data_engine import MarketDataEngine
from connection.mt5_connector import MT5Connector
from intelligence.analyser import IntelligenceAnalyser
from intelligence.models import LiquidityKind, TrendDirection, VolatilityRegime
from storage.database import create_test_session_factory

pytestmark = pytest.mark.skipif(
    os.getenv("GOLDEN_EYE_RUN_MT5_TESTS") != "1",
    reason="Set GOLDEN_EYE_RUN_MT5_TESTS=1 to run live demo MT5 integration tests",
)


@pytest.fixture()
def analyser(tmp_path: Path) -> IntelligenceAnalyser:
    connector = MT5Connector()
    connector.connect()
    factory = create_test_session_factory(f"sqlite:///{tmp_path / 'intelligence.db'}")
    engine = MarketDataEngine(connector, MarketData(connector), factory)
    engine.sync_all("XAUUSD", count=500)
    yield IntelligenceAnalyser(engine, "XAUUSD")
    connector.disconnect()


def test_report_covers_every_timeframe(analyser: IntelligenceAnalyser) -> None:
    report = analyser.analyse()
    assert report.symbol == "XAUUSD"
    assert set(report.timeframes) == set(TIMEFRAMES)
    for timeframe in TIMEFRAMES:
        item = report.timeframes[timeframe]
        assert len(item.candles) > 50
        assert item.trend.direction in set(TrendDirection)
        assert item.volatility.latest_atr > 0
        assert item.volatility.regime in set(VolatilityRegime)
        assert len(item.sessions) > 0


def test_higher_timeframe_levels_are_available(analyser: IntelligenceAnalyser) -> None:
    report = analyser.analyse()
    kinds = {level.kind for level in report.higher_timeframe_levels}
    assert LiquidityKind.PREVIOUS_DAY_HIGH in kinds
    assert LiquidityKind.PREVIOUS_DAY_LOW in kinds
    assert LiquidityKind.PREVIOUS_WEEK_HIGH in kinds
    assert LiquidityKind.PREVIOUS_WEEK_LOW in kinds


def test_analysis_excludes_forming_candle(analyser: IntelligenceAnalyser) -> None:
    report = analyser.analyse()
    for timeframe in TIMEFRAMES:
        stored = analyser.engine.stored_candles("XAUUSD", timeframe, limit=10)
        assert report.timeframes[timeframe].candles[-1].time < stored[-1].time
