from __future__ import annotations

from dataclasses import replace

import MetaTrader5 as mt5

from connection.account_manager import SymbolSpec
from config.risk_limits import RiskLimits
from intelligence.models import Direction, TrendDirection
from risk.models import RiskContext
from risk.risk_engine import RiskEngine
from strategy.models import SetupProposal


def _proposal() -> SetupProposal:
    return SetupProposal(
        symbol="XAUUSD",
        direction=Direction.BULLISH,
        score=100,
        confirmations=("higher_timeframe_aligned",),
        higher_timeframe_bias=TrendDirection.BULLISH,
        setup_timeframe="H1",
        entry_timeframe="M5",
        entry=2000.0,
        stop_loss=1990.0,
        take_profit=2020.0,
        risk_reward=2.0,
        stop_basis="swing_low",
        target_basis="liquidity_level",
        setup_time=1,
        market_structure="BOS",
        liquidity_conditions="sweep",
        fvg_info="fvg",
        session="LONDON",
        spread_points=15,
        volatility_regime="NORMAL",
    )


def _symbol_spec() -> SymbolSpec:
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
        stops_level_points=0,
        trade_mode=mt5.SYMBOL_TRADE_MODE_FULL,
    )


def _context(**kwargs) -> RiskContext:
    values = {
        "balance": 10000.0,
        "equity": 10000.0,
        "open_positions": 0,
        "trades_today": 0,
        "realized_pnl_today": 0.0,
        "realized_pnl_week": 0.0,
        "consecutive_losses": 0,
        "spread_points": 15,
    }
    values.update(kwargs)
    return RiskContext(**values)


def test_risk_engine_approves_valid_setup_and_sizes_lots() -> None:
    result = RiskEngine().evaluate(_proposal(), _context(), _symbol_spec())

    assert len(result.approved) == 1
    approved = result.approved[0]
    assert approved.lot_size == 0.02
    assert approved.risk_amount == 25.0
    assert approved.stop_distance == 10.0


def test_risk_engine_rejects_maximum_positions() -> None:
    result = RiskEngine().evaluate(_proposal(), _context(open_positions=1), _symbol_spec())

    assert result.approved == ()
    assert "maximum_positions_reached" in result.rejected[0].reasons


def test_risk_engine_rejects_daily_loss_limit() -> None:
    result = RiskEngine().evaluate(
        _proposal(), _context(realized_pnl_today=-50.0), _symbol_spec()
    )

    assert "daily_loss_limit_reached" in result.rejected[0].reasons


def test_risk_engine_rejects_invalid_stop() -> None:
    proposal = replace(_proposal(), stop_loss=2005.0)
    result = RiskEngine().evaluate(proposal, _context(), _symbol_spec())

    assert "invalid_bullish_stop" in result.rejected[0].reasons


def test_risk_engine_rejects_wide_spread() -> None:
    result = RiskEngine().evaluate(
        _proposal(), _context(spread_points=51), _symbol_spec()
    )

    assert "spread_too_wide" in result.rejected[0].reasons


def test_risk_engine_rejects_missing_stop_loss() -> None:
    proposal = replace(_proposal(), stop_loss=0.0)
    result = RiskEngine().evaluate(proposal, _context(), _symbol_spec())

    assert "missing_stop_loss" in result.rejected[0].reasons


def test_risk_engine_does_not_round_up_above_risk_budget() -> None:
    spec = replace(_symbol_spec(), volume_min=0.03)
    result = RiskEngine().evaluate(_proposal(), _context(), spec)

    assert result.approved == ()
    assert result.rejected[0].reasons == ("calculated_lot_below_minimum",)


def test_risk_engine_rejects_target_on_wrong_side_of_entry() -> None:
    proposal = replace(_proposal(), take_profit=1999.0)
    result = RiskEngine().evaluate(proposal, _context(), _symbol_spec())

    assert result.rejected[0].reasons == ("invalid_bullish_target",)


def test_risk_engine_vetoes_when_emergency_stop_is_active() -> None:
    result = RiskEngine().evaluate(
        _proposal(), _context(emergency_stop=True), _symbol_spec()
    )

    assert result.approved == ()
    assert "emergency_stop_active" in result.rejected[0].reasons


def test_risk_engine_applies_exposure_limit() -> None:
    limits = RiskLimits(max_exposure_lots=0.10)
    proposal = replace(_proposal(), stop_loss=1999.0)
    result = RiskEngine(limits).evaluate(proposal, _context(), _symbol_spec())

    assert len(result.approved) == 1
    assert result.approved[0].lot_size == 0.10


def test_risk_engine_rejects_consecutive_loss_limit() -> None:
    result = RiskEngine().evaluate(
        _proposal(), _context(consecutive_losses=2), _symbol_spec()
    )

    assert result.approved == ()
    assert "consecutive_loss_limit_reached" in result.rejected[0].reasons
