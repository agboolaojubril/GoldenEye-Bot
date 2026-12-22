from __future__ import annotations

from pathlib import Path

import pytest

from config.settings import Settings
from connection.mt5_connector import MT5ConnectionError
from monitoring.emergency_stop import EmergencyStopStore
from monitoring.health_monitor import run_monitor_once
from storage.database import create_test_session_factory


def test_emergency_stop_persists_until_cleared(tmp_path: Path) -> None:
    factory = create_test_session_factory(f"sqlite:///{tmp_path / 'monitor.db'}")
    store = EmergencyStopStore(factory)

    assert store.is_active() is False
    active = store.activate("M5 data is stale")
    assert active.active is True
    assert active.reason == "M5 data is stale"

    reopened = EmergencyStopStore(factory)
    assert reopened.is_active() is True
    assert reopened.clear().active is False
    assert reopened.state().reason == "manually_cleared"


def test_emergency_stop_accumulates_distinct_failure_reasons(tmp_path: Path) -> None:
    factory = create_test_session_factory(f"sqlite:///{tmp_path / 'monitor.db'}")
    store = EmergencyStopStore(factory)

    store.activate("database unhealthy")
    state = store.activate("unprotected position")

    assert state.active is True
    assert state.reason == "database unhealthy; unprotected position"


def test_emergency_stop_rejects_empty_reason(tmp_path: Path) -> None:
    factory = create_test_session_factory(f"sqlite:///{tmp_path / 'monitor.db'}")
    store = EmergencyStopStore(factory)

    with pytest.raises(ValueError, match="must not be empty"):
        store.activate(" ")


def test_monitor_latches_stop_when_mt5_is_unavailable(monkeypatch, tmp_path: Path) -> None:
    factory = create_test_session_factory(f"sqlite:///{tmp_path / 'monitor.db'}")
    monkeypatch.setattr("monitoring.health_monitor.configure_database", lambda _settings: None)
    monkeypatch.setattr("monitoring.health_monitor.session_factory", lambda: factory)
    monkeypatch.setattr("monitoring.health_monitor.database_health", lambda _factory: True)

    class UnavailableConnector:
        def __init__(self, _settings) -> None:
            pass

        def __enter__(self):
            raise MT5ConnectionError("terminal unavailable")

        def __exit__(self, *_args) -> None:
            pass

    monkeypatch.setattr("monitoring.health_monitor.MT5Connector", UnavailableConnector)
    report = run_monitor_once(Settings())

    assert report.healthy is False
    assert report.emergency_stop.active is True
    assert "terminal unavailable" in report.emergency_stop.reason
