from __future__ import annotations

import time
from types import SimpleNamespace

import MetaTrader5 as mt5

from config.settings import CoreSettings, Settings, TradingMode
from execution.execution_engine import ExecutionContext, ExecutionEngine, client_order_tag
from execution.models import OrderRequest
from execution.reconciliation import reconcile_executions
from intelligence.models import Direction
from storage.database import create_test_session_factory
from storage.trade_journal import JournalEvent, TradeJournal
from tests.unit.test_execution_engine import FakeConnector, _spec


def _settings() -> Settings:
    return Settings(
        core=CoreSettings(
            trading_mode=TradingMode.HUMAN_APPROVED_DEMO, demo_authorized=True
        )
    )


def _request() -> OrderRequest:
    return OrderRequest(
        symbol="XAUUSD",
        direction=Direction.BULLISH,
        lot_size=0.02,
        entry=2000.0,
        stop_loss=1990.0,
        take_profit=2020.0,
    )


def _engine(factory, settings: Settings, monkeypatch, *, price: float = 2000.0) -> ExecutionEngine:
    sends = []

    def fake_order_send(payload):
        sends.append(payload)
        return SimpleNamespace(
            retcode=mt5.TRADE_RETCODE_DONE,
            order=123456,
            deal=654321,
            price=price,
            comment="done",
        )

    monkeypatch.setattr(mt5, "order_send", fake_order_send)
    journal = TradeJournal(factory)
    stop = _FakeStop()
    engine = ExecutionEngine(FakeConnector(), settings, emergency_stop_store=stop, journal=journal)
    engine.sends = sends
    engine.stop = stop
    return engine


class _FakeStop:
    def __init__(self) -> None:
        self.active = False
        self.reason = ""

    def is_active(self) -> bool:
        return self.active

    def activate(self, reason: str) -> None:
        self.active = True
        self.reason = reason


def test_idempotency_prevents_duplicate_order_send(monkeypatch) -> None:
    factory = create_test_session_factory("sqlite:///:memory:")
    engine = _engine(factory, _settings(), monkeypatch)
    context = ExecutionContext(dry_run=False, market_open=True)

    first = engine.execute_request(_request(), _spec(), context, idempotency_key="approval:abc")
    second = engine.execute_request(_request(), _spec(), context, idempotency_key="approval:abc")

    assert first.sent is True
    assert first.order_ticket == 123456
    assert first.deal_ticket == 654321
    assert len(engine.sends) == 1
    assert second.sent is False
    assert "duplicate_order_suppressed" in second.reasons
    assert engine.sends[0]["comment"] == client_order_tag("approval:abc")


def test_slippage_is_recorded_and_flagged_when_excessive(monkeypatch) -> None:
    factory = create_test_session_factory("sqlite:///:memory:")
    engine = _engine(factory, _settings(), monkeypatch, price=2001.0)
    decision = engine.execute_request(
        _request(), _spec(), ExecutionContext(dry_run=False), idempotency_key="approval:slip"
    )
    assert decision.slippage_points == 100.0
    assert "slippage_exceeded_deviation" in decision.reasons
    result = TradeJournal(factory).event_by_key("order-result:approval:slip")
    assert result is not None
    assert result.details["slippage_points"] == 100.0


def test_reconciliation_detects_unreconciled_dispatch_and_halts(monkeypatch) -> None:
    factory = create_test_session_factory("sqlite:///:memory:")
    journal = TradeJournal(factory)
    journal.record(
        JournalEvent(
            event_key="order-dispatch:approval:lost",
            event_type="order_dispatch",
            event_time=int(time.time()) - 600,
            symbol="XAUUSD",
            direction="BULLISH",
            status="dispatching",
            details={"client_order_id": client_order_tag("approval:lost")},
        )
    )
    monkeypatch.setattr("execution.reconciliation.session_factory", lambda: factory)
    monkeypatch.setattr(mt5, "positions_get", lambda **_: ())
    monkeypatch.setattr(mt5, "history_deals_get", lambda *_: ())

    report = reconcile_executions(_settings(), halt_on_unreconciled=True, connector=FakeConnector())

    assert report.unreconciled_blocked == 1
    assert report.emergency_stop_activated is True
    assert journal.event_by_key("order-result:approval:lost").status == "unreconciled_blocked"


def test_reconciliation_verifies_protective_orders_on_restart(monkeypatch) -> None:
    factory = create_test_session_factory("sqlite:///:memory:")
    journal = TradeJournal(factory)
    tag = client_order_tag("approval:filled")
    journal.record(
        JournalEvent(
            event_key="order-dispatch:approval:filled",
            event_type="order_dispatch",
            event_time=int(time.time()) - 60,
            symbol="XAUUSD",
            direction="BULLISH",
            status="dispatching",
            details={"client_order_id": tag},
        )
    )
    position = SimpleNamespace(
        ticket=123456, symbol="XAUUSD", volume=0.02, price_open=2000.0,
        sl=1990.0, tp=2020.0, comment=tag, magic=810081,
    )
    monkeypatch.setattr("execution.reconciliation.session_factory", lambda: factory)
    monkeypatch.setattr(mt5, "positions_get", lambda **_: (position,))
    monkeypatch.setattr(mt5, "history_deals_get", lambda *_: ())

    report = reconcile_executions(_settings(), connector=FakeConnector())

    assert report.reconciled_protected == 1
    assert report.unprotected_positions == ()
    result = journal.event_by_key("order-result:approval:filled")
    assert result.status == "reconciled_protected"
    assert result.details["protective_orders_verified"] is True


def test_reconciliation_alerts_on_unprotected_position(monkeypatch) -> None:
    factory = create_test_session_factory("sqlite:///:memory:")
    journal = TradeJournal(factory)
    position = SimpleNamespace(
        ticket=999, symbol="XAUUSD", volume=0.01, price_open=2000.0,
        sl=0.0, tp=2020.0, comment="GE:abc", magic=810081,
    )
    monkeypatch.setattr("execution.reconciliation.session_factory", lambda: factory)
    monkeypatch.setattr(mt5, "positions_get", lambda **_: (position,))
    monkeypatch.setattr(mt5, "history_deals_get", lambda *_: ())

    report = reconcile_executions(_settings(), connector=FakeConnector())

    assert report.unprotected_positions == (999,)
    assert journal.event_by_key("protection-alert:999") is not None
