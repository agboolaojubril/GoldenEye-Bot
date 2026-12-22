from __future__ import annotations

import MetaTrader5 as mt5
import pytest

from backtesting.broker_hours import BrokerHours
from backtesting.models import BacktestCosts
from connection.account_manager import SymbolSpec
from connection.market_data import Candle
from forward.evidence import (
    ForwardDecision,
    ForwardLedger,
    paper_decision_key,
    resolve_paper_trade,
)
from storage.database import create_test_session_factory

_BASE_TIME = 1_700_000_000


def _spec(*, spread_points: int = 15) -> SymbolSpec:
    return SymbolSpec(
        symbol="XAUUSD",
        digits=2,
        point=0.01,
        spread_points=spread_points,
        contract_size=100.0,
        tick_size=0.01,
        tick_value=0.781274,
        volume_min=0.01,
        volume_max=100.0,
        volume_step=0.01,
        profit_currency="USD",
        stops_level_points=0,
        trade_mode=mt5.SYMBOL_TRADE_MODE_FULL,
        swap_mode=1,
        swap_long=12.6,
        swap_short=4.6,
    )


def _candle(
    index: int,
    *,
    open_price: float,
    high: float,
    low: float,
    close: float,
    spread_points: int = 15,
    base_time: int = _BASE_TIME,
) -> Candle:
    return Candle(
        time=base_time + index * 300,
        open=open_price,
        high=high,
        low=low,
        close=close,
        tick_volume=100,
        spread_points=spread_points,
        real_volume=0,
    )


def _decision(
    *,
    decision_time: int = _BASE_TIME,
    direction: str = "BULLISH",
    stop_loss: float = 1995.0,
    take_profit: float = 2012.0,
    lot_size: float = 0.01,
) -> ForwardDecision:
    return ForwardDecision(
        event_key=paper_decision_key(
            symbol="XAUUSD",
            decision_time=decision_time,
            direction=direction,
            score=8,
            stop_loss=stop_loss,
            take_profit=take_profit,
        ),
        decision_time=decision_time,
        symbol="XAUUSD",
        direction=direction,
        score=8,
        lot_size=lot_size,
        planned_entry=2000.0,
        stop_loss=stop_loss,
        take_profit=take_profit,
        risk_amount=3.91,
        status="pending",
        details={"planned_entry": 2000.0, "spread_points": 15},
    )


def _hours() -> BrokerHours:
    return BrokerHours(frozenset(), frozenset(), frozenset())


def _costs() -> BacktestCosts:
    return BacktestCosts()


def test_forward_decision_is_idempotent_and_resolves_stop_first() -> None:
    decision = _decision()
    candles = (
        _candle(0, open_price=2000.0, high=2006.0, low=1999.5, close=2003.0),
        _candle(1, open_price=2003.0, high=2013.0, low=1994.0, close=2000.0),
    )
    outcome = resolve_paper_trade(
        decision, candles, _spec(), costs=_costs(), broker_hours=_hours()
    )
    assert outcome is not None
    assert outcome.status == "closed"
    assert outcome.reason == "stop_loss"
    assert outcome.entry == pytest.approx(2000.25)
    assert outcome.exit_price == pytest.approx(1994.90)
    assert outcome.profit < 0
    assert outcome.commission == pytest.approx(0.07)
    assert outcome.slippage_cost > 0
    assert outcome.spread_cost > 0

    factory = create_test_session_factory("sqlite:///:memory:")
    ledger = ForwardLedger(factory, "XAUUSD")
    assert ledger.record_decision(decision) is True
    assert ledger.record_decision(decision) is False
    assert len(ledger.pending()) == 1
    assert ledger.apply_outcome(decision.event_key, outcome) is True
    assert ledger.apply_outcome(decision.event_key, outcome) is False
    summary = ledger.summary()
    assert summary.closed == 1
    assert summary.pending == 0
    assert summary.deployment_ready is False
    assert summary.evidence_sufficient is False


def test_forward_resolution_never_uses_bars_before_decision() -> None:
    decision = _decision()
    earlier = (
        _candle(-2, open_price=2000.0, high=2013.0, low=1994.0, close=2000.0),
        _candle(-1, open_price=2000.0, high=2013.0, low=1994.0, close=2000.0),
    )
    assert resolve_paper_trade(
        decision, earlier, _spec(), costs=_costs(), broker_hours=_hours()
    ) is None
    future = earlier + (
        _candle(0, open_price=2000.0, high=2013.0, low=1999.0, close=2001.0),
        _candle(1, open_price=2001.0, high=2004.0, low=2000.0, close=2002.0),
    )
    outcome = resolve_paper_trade(
        decision, future, _spec(), costs=_costs(), broker_hours=_hours()
    )
    assert outcome is not None
    assert outcome.entry_time == _BASE_TIME
    assert outcome.exit_time == _BASE_TIME
    assert outcome.reason == "take_profit"


def test_forward_resolution_cancels_wide_spread_or_below_minimum_rr() -> None:
    decision = _decision()
    wide = (_candle(0, open_price=2000.0, high=2006.0, low=1999.0, close=2001.0, spread_points=60),)
    outcome = resolve_paper_trade(
        decision, wide, _spec(), costs=_costs(), broker_hours=_hours()
    )
    assert outcome is not None
    assert outcome.status == "cancelled"
    assert outcome.reason == "spread_too_wide"

    narrow_rr = _decision(stop_loss=1999.9, take_profit=2000.5)
    regular = (_candle(0, open_price=2000.0, high=2006.0, low=1999.0, close=2001.0),)
    outcome = resolve_paper_trade(
        narrow_rr, regular, _spec(), costs=_costs(), broker_hours=_hours()
    )
    assert outcome is not None
    assert outcome.status == "cancelled"
    assert outcome.reason == "repriced_below_minimum_rr"


def test_forward_summary_never_authorizes_deployment(tmp_path) -> None:
    factory = create_test_session_factory(f"sqlite:///{tmp_path / 'forward.db'}")
    ledger = ForwardLedger(factory, "XAUUSD")
    from datetime import datetime, timezone

    decision_time = _BASE_TIME
    for _ in range(35):
        while datetime.fromtimestamp(decision_time, tz=timezone.utc).weekday() >= 5:
            decision_time += 86400
        decision = _decision(decision_time=decision_time)
        assert ledger.record_decision(decision) is True
        outcome = resolve_paper_trade(
            decision,
            (
                _candle(
                    0,
                    open_price=2000.0,
                    high=2013.0,
                    low=1999.0,
                    close=2005.0,
                    base_time=decision.decision_time,
                ),
                _candle(
                    1,
                    open_price=2005.0,
                    high=2013.0,
                    low=2004.0,
                    close=2008.0,
                    base_time=decision.decision_time,
                ),
            ),
            _spec(),
            costs=_costs(),
            broker_hours=_hours(),
        )
        assert outcome is not None and outcome.status == "closed"
        assert ledger.apply_outcome(decision.event_key, outcome) is True
        decision_time += 86400

    summary = ledger.summary()
    assert summary.closed == 35
    assert summary.span_days >= 14
    assert summary.evidence_sufficient is True
    assert summary.deployment_ready is False
    assert summary.net_profit > 0
