from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from config.strategy_config import TIMEFRAMES
from connection.market_data import MarketData
from connection.market_data_engine import MarketDataEngine
from connection.mt5_connector import MT5Connector
from storage.database import create_test_session_factory
from storage.models import CandleRow

pytestmark = pytest.mark.skipif(
    os.getenv("GOLDEN_EYE_RUN_MT5_TESTS") != "1",
    reason="Set GOLDEN_EYE_RUN_MT5_TESTS=1 to run live demo MT5 integration tests",
)


@pytest.fixture()
def engine(tmp_path: Path) -> MarketDataEngine:
    connector = MT5Connector()
    connector.connect()
    factory = create_test_session_factory(f"sqlite:///{tmp_path / 'market_data.db'}")
    yield MarketDataEngine(connector, MarketData(connector), factory)
    connector.disconnect()


def test_sync_all_timeframes_persists_candles(engine: MarketDataEngine) -> None:
    results = engine.sync_all("XAUUSD", count=200)
    assert set(results) == set(TIMEFRAMES)
    for timeframe, result in results.items():
        assert result.fetched == 200
        assert result.inserted == 200
        assert result.latest_candle_time > 0
        assert engine.repository.count("XAUUSD", timeframe) == 200


def test_repeated_sync_does_not_duplicate_candles(engine: MarketDataEngine) -> None:
    engine.sync_all("XAUUSD", count=100)
    second = engine.sync_all("XAUUSD", count=100)
    assert all(result.inserted == 0 for result in second.values())
    with engine.repository.factory() as session:
        assert session.query(CandleRow).count() == 500


def test_health_reports_are_consistent(engine: MarketDataEngine) -> None:
    engine.sync_all("XAUUSD", count=300)
    server_now = time.time() + engine.connector.server_time_offset_seconds
    for timeframe in TIMEFRAMES:
        report = engine.health("XAUUSD", timeframe)
        assert report.candle_count == 300
        assert report.latest_candle_time is not None
        assert report.latest_candle_time <= server_now
        assert report.age_seconds is not None and report.age_seconds >= 0
        assert report.missing_candle_count >= 0
        assert report.latest_server_time is not None
        assert report.reliable is True


def test_require_reliable_rejects_empty_database(engine: MarketDataEngine) -> None:
    from connection.trading_sessions import DataQualityError

    with pytest.raises(DataQualityError):
        engine.require_reliable("XAUUSD", "H1")
