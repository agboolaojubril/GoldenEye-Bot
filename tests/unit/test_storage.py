from __future__ import annotations

from pathlib import Path

from connection.market_data import Candle
from storage.candle_repository import CandleRepository
from storage.database import create_test_session_factory, database_health


def sample_candles() -> tuple[Candle, ...]:
    return tuple(
        Candle(1000 + index * 300, 100.0 + index, 102.0 + index, 99.0 + index, 101.0 + index, 5, 15, 0)
        for index in range(3)
    )


def test_repository_upsert_is_idempotent(tmp_path: Path) -> None:
    factory = create_test_session_factory(f"sqlite:///{tmp_path / 'storage.db'}")
    repository = CandleRepository(factory)
    candles = sample_candles()
    assert repository.upsert("XAUUSD", "M5", candles) == 3
    assert repository.upsert("XAUUSD", "M5", candles) == 0
    assert repository.count("XAUUSD", "M5") == 3
    assert repository.upsert("XAUUSD", "H1", candles) == 3
    assert repository.count("XAUUSD", "H1") == 3


def test_repository_load_returns_ascending_candles(tmp_path: Path) -> None:
    factory = create_test_session_factory(f"sqlite:///{tmp_path / 'storage.db'}")
    repository = CandleRepository(factory)
    repository.upsert("XAUUSD", "M5", sample_candles())
    loaded = repository.load("XAUUSD", "M5", limit=2)
    assert [candle.time for candle in loaded] == [1300, 1600]
    assert repository.latest_time("XAUUSD", "M5") == 1600
    assert repository.latest_time("XAUUSD", "H1") is None


def test_sync_state_round_trip(tmp_path: Path) -> None:
    factory = create_test_session_factory(f"sqlite:///{tmp_path / 'storage.db'}")
    repository = CandleRepository(factory)
    assert repository.get_sync_state("XAUUSD", "M5") is None
    repository.set_sync_state("XAUUSD", "M5", 1600, 1700, 3)
    state = repository.get_sync_state("XAUUSD", "M5")
    assert state is not None
    assert state.last_candle_time == 1600
    assert state.last_sync_server_time == 1700
    assert state.synced_rows == 3


def test_database_health_check(tmp_path: Path) -> None:
    factory = create_test_session_factory(f"sqlite:///{tmp_path / 'storage.db'}")
    assert database_health(factory) is True
