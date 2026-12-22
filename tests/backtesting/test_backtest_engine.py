from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone

import MetaTrader5 as mt5
import pytest

from backtesting.backtest_engine import (
    BacktestEngine,
    _HistoricalDataView,
    _closed_candle,
    _metrics,
    _next_candle_index,
    _reprice_for_fill,
    simulate_exit,
)
from connection.account_manager import SymbolSpec
from connection.market_data import Candle
from intelligence.models import TradingSession
from strategy.strategy_engine import StrategyContext, StrategyEngine
from tests.strategy_helpers import make_report


def _candle(
    time: int,
    *,
    open_price: float,
    high: float,
    low: float,
    close: float,
    spread: int = 2,
) -> Candle:
    return Candle(time, open_price, high, low, close, 10, spread, 0)


def _spec() -> SymbolSpec:
    return SymbolSpec(
        symbol="XAUUSD",
        digits=2,
        point=0.01,
        spread_points=2,
        contract_size=100.0,
        tick_size=0.01,
        tick_value=1.0,
        volume_min=0.01,
        volume_max=10.0,
        volume_step=0.01,
        profit_currency="USD",
        stops_level_points=0,
        trade_mode=mt5.SYMBOL_TRADE_MODE_FULL,
    )


def test_historical_view_excludes_forming_and_future_candles() -> None:
    candles = (
        _candle(0, open_price=100, high=101, low=99, close=100),
        _candle(300, open_price=100, high=102, low=99, close=101),
        _candle(600, open_price=101, high=103, low=100, close=102),
    )
    view = _HistoricalDataView(
        "XAUUSD", {"M5": candles}, decision_time=600, history_limit=100
    )

    viewed = view.stored_candles("XAUUSD", "M5")

    assert [candle.time for candle in viewed[:-1]] == [0, 300]
    assert viewed[-1].time == 600
    assert viewed[-1].open == viewed[-1].close == 101


def test_indexed_candle_lookups_preserve_close_and_fill_boundaries() -> None:
    candles = (
        _candle(0, open_price=100, high=101, low=99, close=100),
        _candle(300, open_price=100, high=102, low=99, close=101),
        _candle(600, open_price=101, high=103, low=100, close=102),
    )
    times = tuple(candle.time for candle in candles)

    assert _closed_candle(candles, 600, "M5", times) == candles[1]
    assert _next_candle_index(candles, 600, times) == 2
    assert _next_candle_index(candles, 901, times) is None


@pytest.mark.parametrize(
    ("direction", "fill_offset"),
    (("BULLISH", 1), ("BEARISH", -1)),
)
def test_backtest_reprices_risk_reward_at_fill(direction: str, fill_offset: int) -> None:
    report = make_report(direction, 2000.0)
    proposal = StrategyEngine().evaluate(
        report,
        StrategyContext(
            price=2000.0,
            spread_points=15,
            server_time=1_700_000_100,
            session=TradingSession.LONDON,
        ),
    ).proposals[0]
    initial_risk = abs(proposal.entry - proposal.stop_loss)
    target = (
        proposal.entry + 4 * initial_risk
        if direction == "BULLISH"
        else proposal.entry - 4 * initial_risk
    )
    wide_target = replace(proposal, take_profit=target, risk_reward=4.0)

    repriced = _reprice_for_fill(
        wide_target,
        proposal.entry + fill_offset * initial_risk / 2,
        spread_points=18,
        minimum_risk_reward=2.0,
    )

    assert repriced is not None
    assert repriced.risk_reward == pytest.approx(7 / 3)
    assert repriced.spread_points == 18
    assert (
        _reprice_for_fill(
            wide_target,
            proposal.entry + fill_offset * 2 * initial_risk,
            spread_points=18,
            minimum_risk_reward=2.0,
        )
        is None
    )


def test_long_same_bar_stop_and_target_hit_uses_conservative_stop() -> None:
    bars = (
        _candle(600, open_price=100, high=112, low=94, close=105),
    )

    result = simulate_exit(
        bars,
        0,
        "BULLISH",
        entry=100,
        stop_loss=95,
        take_profit=110,
        lot_size=0.1,
        symbol_spec=_spec(),
    )

    assert result is not None
    assert result[1:] == (95, -50.0, "stop_loss")


def test_short_exit_accounts_for_spread() -> None:
    bars = (
        _candle(600, open_price=100, high=101, low=98.5, close=99, spread=10),
    )

    result = simulate_exit(
        bars,
        0,
        "BEARISH",
        entry=100,
        stop_loss=105,
        take_profit=99,
        lot_size=0.1,
        symbol_spec=_spec(),
    )

    assert result is not None
    assert result[1] == pytest.approx(99.0)
    assert result[2] == pytest.approx(10.0)
    assert result[3] == "take_profit"


def test_performance_metrics_calculate_profit_factor_and_drawdown() -> None:
    metrics = _metrics((10.0, -4.0, 2.0, -8.0))

    assert metrics.trades == 4
    assert metrics.wins == 2
    assert metrics.losses == 2
    assert metrics.net_profit == 0.0
    assert metrics.profit_factor == pytest.approx(1.0)
    assert metrics.maximum_drawdown == 10.0


def test_backtest_rejects_insufficient_historical_timeframes() -> None:
    now = int(datetime(2026, 12, 21, tzinfo=timezone.utc).timestamp())
    candles = tuple(
        _candle(now + index * 300, open_price=100, high=101, low=99, close=100)
        for index in range(9)
    )
    engine = BacktestEngine(warmup_candles=10, history_limit=20)

    with pytest.raises(ValueError, match="Insufficient"):
        engine.run(
            "XAUUSD",
            {timeframe: candles for timeframe in ("D1", "H4", "H1", "M15", "M5")},
            _spec(),
        )
