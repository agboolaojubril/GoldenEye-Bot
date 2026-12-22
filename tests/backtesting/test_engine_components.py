from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from backtesting.bid_ask import bid_ask_series, entry_quote, exit_quote
from backtesting.broker_hours import BrokerHours
from backtesting.metrics import metrics_from_trades
from backtesting.models import BacktestCosts, BacktestMetrics, BacktestTrade
from backtesting.splits import build_dataset_plan, build_walk_forward_folds, in_embargo, split_for_time
from connection.market_data import Candle
from tests.backtesting.test_backtest_engine import _candle, _spec


def test_bid_ask_series_adds_spread_to_all_ask_prices() -> None:
    candle = _candle(600, open_price=100, high=102, low=98, close=101, spread=10)

    bar = bid_ask_series((candle,), 0.01)[0]

    assert bar.bid_open == 100
    assert bar.ask_open == pytest.approx(100.10)
    assert bar.ask_high == pytest.approx(102.10)
    assert bar.ask_low == pytest.approx(98.10)
    assert bar.spread_price == pytest.approx(0.10)


def test_entry_and_exit_quotes_apply_adverse_slippage() -> None:
    bar = bid_ask_series(
        (_candle(600, open_price=100, high=112, low=94, close=105, spread=10),), 0.01
    )[0]

    long_entry, long_bid, long_ask = entry_quote("BULLISH", bar, 10.0, 0.01)
    short_entry, _, _ = entry_quote("BEARISH", bar, 10.0, 0.01)
    long_stop, _, _, long_reason = exit_quote("BULLISH", bar, 95.0, 110.0, 10.0, 0.01)
    short_stop, _, _, short_reason = exit_quote("BEARISH", bar, 105.0, 99.0, 10.0, 0.01)

    assert long_entry == pytest.approx(100.20)
    assert short_entry == pytest.approx(99.90)
    assert long_bid == 100
    assert long_ask == pytest.approx(100.10)
    assert long_stop == pytest.approx(94.90)
    assert short_stop == pytest.approx(105.10)
    assert long_reason == short_reason == "stop_loss"


def test_broker_hours_respects_break_and_early_close() -> None:
    hours = BrokerHours(
        holidays=frozenset({date(2026, 12, 25)}),
        break_hours=frozenset({23, 0}),
        early_close_dates=frozenset({date(2026, 11, 26)}),
    )
    at = lambda hour: int(  # noqa: E731
        datetime(2026, 12, 22, hour, tzinfo=timezone.utc).timestamp()
    )
    early = int(datetime(2026, 11, 26, 21, tzinfo=timezone.utc).timestamp())
    holiday = int(datetime(2026, 12, 25, 12, tzinfo=timezone.utc).timestamp())

    assert hours.is_open(at(12))
    assert not hours.is_open(at(23))
    assert not hours.is_open(early)
    assert not hours.is_open(holiday)


def test_swap_nights_count_triple_wednesday_rollover() -> None:
    hours = BrokerHours(frozenset(), frozenset(), frozenset())
    monday = int(datetime(2026, 12, 21, 10, tzinfo=timezone.utc).timestamp())
    thursday = int(datetime(2026, 12, 24, 10, tzinfo=timezone.utc).timestamp())

    assert hours.swap_nights(monday, thursday, triple_weekday=2) == 5
    assert hours.swap_nights(monday, monday + 3600, triple_weekday=2) == 0


def test_dataset_splits_are_chronological_with_embargo() -> None:
    times = tuple(index * 3600 for index in range(1000))

    plan = build_dataset_plan(times, embargo_hours=48)

    assert [window.name for window in plan.windows] == [
        "development",
        "validation",
        "out_of_sample",
    ]
    assert plan.windows[0].end < plan.windows[1].start
    assert plan.windows[1].end < plan.windows[2].start
    assert in_embargo(plan, plan.windows[0].end + 1)
    assert split_for_time(plan, times[10]) == "development"
    assert split_for_time(plan, times[990]) == "out_of_sample"


def test_walk_forward_folds_are_ordered_and_purged() -> None:
    times = tuple(index * 3600 for index in range(1000))

    folds = build_walk_forward_folds(times, embargo_hours=48)

    assert len(folds) >= 3
    for fold in folds:
        assert fold.test_start > fold.train_end + 3600
    for first, second in zip(folds, folds[1:]):
        assert second.train_end >= first.train_end


def test_metrics_include_expectancy_streaks_and_cost_attribution() -> None:
    trades = (
        BacktestTrade(
            decision_time=0, entry_time=60, exit_time=600, symbol="XAUUSD",
            direction="BULLISH", score=80, lot_size=0.01, entry=2000, exit=2002,
            stop_loss=1995, take_profit=2010, profit=20.0, exit_reason="take_profit",
            out_of_sample=False, commission=0.07, slippage_cost=0.16,
            swap_cost=0.13, spread_cost=0.15, realized_risk_reward=4.0,
        ),
        BacktestTrade(
            decision_time=3600, entry_time=3660, exit_time=4200, symbol="XAUUSD",
            direction="BEARISH", score=80, lot_size=0.01, entry=2000, exit=1996,
            stop_loss=2005, take_profit=1990, profit=-10.0, exit_reason="stop_loss",
            out_of_sample=False, commission=0.07, slippage_cost=0.16,
            swap_cost=0.0, spread_cost=0.15, realized_risk_reward=1.0,
        ),
    )

    metrics = metrics_from_trades(trades, initial_equity=1000.0)

    assert metrics.expectancy == pytest.approx(5.0)
    assert metrics.average_win == pytest.approx(20.0)
    assert metrics.average_loss == pytest.approx(-10.0)
    assert metrics.average_reward_to_risk == pytest.approx(2.5)
    assert metrics.profit_factor == pytest.approx(2.0)
    assert metrics.total_commission == pytest.approx(0.14)
    assert metrics.total_swap == pytest.approx(0.13)
    assert metrics.total_transaction_costs == pytest.approx(0.89)


def test_cost_model_rejects_negative_values() -> None:
    with pytest.raises(ValueError):
        BacktestCosts(commission_per_lot=-1.0)
