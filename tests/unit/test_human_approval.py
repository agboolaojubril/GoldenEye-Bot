from __future__ import annotations

import pytest

from backend.api import app as dashboard_api
from backend.services import dashboard_service
from config.settings import CoreSettings, Settings, TradingMode
from storage.database import create_test_session_factory
from storage.trade_journal import JournalEvent, TradeJournal


def _settings(mode: TradingMode = TradingMode.ANALYSIS_ONLY, demo_authorized: bool = False) -> Settings:
    return Settings(
        core=CoreSettings(trading_mode=mode, demo_authorized=demo_authorized)
    )


def test_execute_approved_order_blocked_in_analysis_only(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings()
    with pytest.raises(PermissionError, match="HUMAN_APPROVED_DEMO"):
        dashboard_service.execute_approved_order(settings, "approval:test")


def test_execute_approved_order_requires_human_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    factory = create_test_session_factory("sqlite:///:memory:")
    monkeypatch.setattr(dashboard_service, "session_factory", lambda: factory)
    journal = TradeJournal(factory)
    journal.record(
        JournalEvent(
            event_key="approval:test",
            event_type="approval_request",
            event_time=1,
            symbol="XAUUSD",
            direction="BULLISH",
            status="pending_approval",
            score=90,
            volume=0.01,
            entry=2000.0,
            stop_loss=1990.0,
            take_profit=2040.0,
        )
    )
    settings = _settings(TradingMode.HUMAN_APPROVED_DEMO, demo_authorized=True)
    with pytest.raises(PermissionError, match="human approval"):
        dashboard_service.execute_approved_order(settings, "approval:test")


def test_approve_endpoint_never_sends_orders_in_analysis_only(monkeypatch: pytest.MonkeyPatch) -> None:
    factory = create_test_session_factory("sqlite:///:memory:")
    monkeypatch.setattr(dashboard_api, "settings", _settings())
    monkeypatch.setattr(dashboard_service, "session_factory", lambda: factory)
    journal = TradeJournal(factory)
    journal.record(
        JournalEvent(
            event_key="approval:test",
            event_type="approval_request",
            event_time=1,
            symbol="XAUUSD",
            direction="BULLISH",
            status="pending_approval",
            score=90,
            volume=0.01,
            entry=2000.0,
            stop_loss=1990.0,
            take_profit=2040.0,
        )
    )
    result = dashboard_api.post_approve("approval:test")
    assert result["decision"] == "approved_by_human"
    assert "execution" not in result
    assert journal.pending_approval_requests() == ()
