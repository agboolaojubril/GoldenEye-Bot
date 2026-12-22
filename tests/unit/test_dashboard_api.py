from __future__ import annotations

import importlib
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from time import sleep

import pytest
from fastapi import HTTPException

from connection.mt5_connector import MT5ConnectionError
from backend.services import dashboard_service
from backend.services.dashboard_service import _redact_account_ids

dashboard_api = importlib.import_module("backend.api.app")


def test_dashboard_hides_account_login_in_mt5_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable(_settings) -> None:
        raise MT5ConnectionError("Account 123456 on DemoServer is not a demo account")

    monkeypatch.setattr(dashboard_api, "dashboard_snapshot", unavailable)

    with pytest.raises(HTTPException) as error:
        dashboard_api.get_dashboard()

    assert error.value.status_code == 503
    assert "123456" not in error.value.detail


def test_history_sync_reports_mt5_unavailable_without_internal_details(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unavailable(_settings) -> None:
        raise MT5ConnectionError("terminal unavailable")

    monkeypatch.setattr(dashboard_api, "sync_history", unavailable)

    with pytest.raises(HTTPException) as error:
        dashboard_api.post_history_sync()

    assert error.value.status_code == 503
    assert "demo terminal" in error.value.detail


def test_dashboard_log_redacts_account_numbers() -> None:
    line = "Verified demo account login=123456 server=DemoServer"

    assert _redact_account_ids(line) == "Verified demo account login=••••3456 server=DemoServer"


def test_dashboard_log_redacts_account_numbers_in_connection_errors() -> None:
    line = "Account 123456 on DemoServer is not a demo account"

    assert _redact_account_ids(line) == "Account ••••3456 on DemoServer is not a demo account"


def test_dashboard_serializes_mt5_access(monkeypatch: pytest.MonkeyPatch) -> None:
    active = 0
    maximum_active = 0
    state_lock = Lock()

    def build_snapshot(_settings) -> dict[str, bool]:
        nonlocal active, maximum_active
        with state_lock:
            active += 1
            maximum_active = max(maximum_active, active)
        sleep(0.02)
        with state_lock:
            active -= 1
        return {"ok": True}

    monkeypatch.setattr(dashboard_service, "_build_dashboard_snapshot", build_snapshot)

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(dashboard_service.dashboard_snapshot, [dashboard_api.settings] * 4))

    assert results == [{"ok": True}] * 4
    assert maximum_active == 1
