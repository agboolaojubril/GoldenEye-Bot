from __future__ import annotations

from dataclasses import dataclass

import MetaTrader5 as mt5

from config.settings import Settings
from connection.account_manager import SymbolSpec
from execution.execution_engine import ExecutionContext, ExecutionEngine
from execution.models import OrderRequest
from execution.order_validator import OrderValidator
from intelligence.models import Direction, TrendDirection
from monitoring.emergency_stop import EmergencyStopStore
from risk.models import ApprovedTrade
from storage.database import create_test_session_factory
from strategy.models import SetupProposal


class FakeConnector:
    def __init__(self) -> None:
        self.connected = True
        self.last_error_value = "1: Success"

    def require_connection(self) -> None:
        return None

    def last_error(self) -> str:
        return self.last_error_value


def _spec() -> SymbolSpec:
    return SymbolSpec(
        symbol="XAUUSD",
        digits=2,
        point=0.01,
        spread_points=15,
        contract_size=100.0,
        tick_size=0.01,
        tick_value=1.0,
        volume_min=0.01,
        volume_max=100.0,
        volume_step=0.01,
        profit_currency="USD",
        stops_level_points=10,
        trade_mode=mt5.SYMBOL_TRADE_MODE_FULL,
    )


def _proposal(direction: Direction = Direction.BULLISH) -> SetupProposal:
    if direction is Direction.BULLISH:
        entry, stop, target = 2000.0, 1990.0, 2020.0
    else:
        entry, stop, target = 2000.0, 2010.0, 1980.0
    return SetupProposal(
        symbol="XAUUSD",
        direction=direction,
        score=85,
        confirmations=("higher_timeframe_aligned",),
        higher_timeframe_bias=TrendDirection.BULLISH if direction is Direction.BULLISH else TrendDirection.BEARISH,
        setup_timeframe="H1",
        entry_timeframe="M5",
        entry=entry,
        stop_loss=stop,
        take_profit=target,
        risk_reward=2.0,
        stop_basis="swing",
        target_basis="rr",
        setup_time=1,
        market_structure="BOS",
        liquidity_conditions="sweep",
        fvg_info="fvg",
        session="LONDON",
        spread_points=15,
        volatility_regime="NORMAL",
    )


def test_validator_accepts_valid_bullish_order() -> None:
    result = OrderValidator().validate(
        OrderRequest(
            symbol="XAUUSD",
            direction=Direction.BULLISH,
            lot_size=0.02,
            entry=2000.0,
            stop_loss=1990.0,
            take_profit=2020.0,
        ),
        _spec(),
    )

    assert result.ok is True
    assert result.errors == ()
    assert result.normalized_volume == 0.02


def test_validator_rejects_invalid_stop_and_target() -> None:
    result = OrderValidator().validate(
        OrderRequest(
            symbol="XAUUSD",
            direction=Direction.BULLISH,
            lot_size=0.02,
            entry=2000.0,
            stop_loss=2001.0,
            take_profit=1999.0,
        ),
        _spec(),
    )

    assert result.ok is False
    assert "invalid_bullish_stop" in result.errors
    assert "invalid_bullish_target" in result.errors


def test_validator_rejects_too_close_stop() -> None:
    result = OrderValidator().validate(
        OrderRequest(
            symbol="XAUUSD",
            direction=Direction.BULLISH,
            lot_size=0.02,
            entry=2000.0,
            stop_loss=1999.95,
            take_profit=2020.0,
        ),
        _spec(),
    )

    assert "stop_too_close" in result.errors


def test_execution_engine_dry_run_does_not_send(monkeypatch) -> None:
    called = {"value": False}

    def fake_order_send(_payload):
        called["value"] = True
        return None

    monkeypatch.setattr(mt5, "order_send", fake_order_send)
    engine = ExecutionEngine(FakeConnector(), Settings())
    trade = ApprovedTrade(proposal=_proposal(), lot_size=0.02, risk_amount=25.0, stop_distance=10.0)

    decisions = engine.execute_approved((trade,), _spec(), ExecutionContext(dry_run=True))

    assert called["value"] is False
    assert len(decisions) == 1
    assert decisions[0].sent is False
    assert decisions[0].dry_run is True
    assert "dry_run_enabled" in decisions[0].reasons


def test_execution_engine_blocks_when_orders_not_permitted(monkeypatch) -> None:
    called = {"value": False}
    monkeypatch.setattr(mt5, "order_send", lambda _payload: called.__setitem__("value", True))
    engine = ExecutionEngine(FakeConnector(), Settings())
    trade = ApprovedTrade(proposal=_proposal(), lot_size=0.02, risk_amount=25.0, stop_distance=10.0)

    decision = engine.execute_approved((trade,), _spec(), ExecutionContext(dry_run=False))[0]

    assert called["value"] is False
    assert decision.sent is False
    assert "orders_not_permitted_by_mode" in decision.reasons


def test_execution_engine_returns_validation_failure() -> None:
    engine = ExecutionEngine(FakeConnector(), Settings())
    bad = ApprovedTrade(
        proposal=_proposal(). __class__(**{**_proposal().__dict__, "stop_loss": 2001.0}),
        lot_size=0.02,
        risk_amount=25.0,
        stop_distance=10.0,
    )

    decision = engine.execute_approved((bad,), _spec(), ExecutionContext(dry_run=True))[0]

    assert decision.sent is False
    assert decision.validation.ok is False
    assert "invalid_bullish_stop" in decision.validation.errors


def test_execution_engine_blocks_persistently_latched_emergency_stop(monkeypatch, tmp_path) -> None:
    sent = {"value": False}
    monkeypatch.setattr(
        mt5, "order_send", lambda _payload: sent.__setitem__("value", True)
    )
    store = EmergencyStopStore(
        create_test_session_factory(f"sqlite:///{tmp_path / 'emergency.db'}")
    )
    store.activate("unprotected position")
    engine = ExecutionEngine(FakeConnector(), Settings(), emergency_stop_store=store)
    trade = ApprovedTrade(
        proposal=_proposal(), lot_size=0.02, risk_amount=25.0, stop_distance=10.0
    )

    decision = engine.execute_approved(
        (trade,), _spec(), ExecutionContext(dry_run=False)
    )[0]

    assert sent["value"] is False
    assert decision.sent is False
    assert "emergency_stop_active" in decision.reasons
