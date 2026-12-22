from __future__ import annotations

import pytest

from backtesting.metrics import build_performance_report
from backtesting.models import (
    BacktestCosts,
    BacktestResult,
    BacktestTrade,
    DatasetPlan,
    SplitWindow,
    WalkForwardReport,
    WalkForwardResult,
)
from backtesting.validation import (
    DEFAULT_VALIDATION_CRITERIA,
    ValidationCriteria,
    evaluate_validation,
)


def _trade(
    index: int,
    profit: float,
    *,
    split: str = "development",
) -> BacktestTrade:
    return BacktestTrade(
        decision_time=index * 3600,
        entry_time=index * 3600 + 60,
        exit_time=index * 3600 + 600,
        symbol="XAUUSD",
        direction="BULLISH",
        score=80,
        lot_size=0.01,
        entry=2000.0,
        exit=2001.0,
        stop_loss=1995.0,
        take_profit=2010.0,
        profit=profit,
        exit_reason="take_profit" if profit > 0 else "stop_loss",
        out_of_sample=split == "out_of_sample",
        split=split,
        commission=0.07,
    )


def _plan() -> DatasetPlan:
    return DatasetPlan(
        windows=(
            SplitWindow("development", 0, 28 * 3600, 28),
            SplitWindow("validation", 30 * 3600, 39 * 3600, 10),
            SplitWindow("out_of_sample", 41 * 3600, 60 * 3600, 20),
        ),
        embargo_seconds=3600,
        embargo_gaps=((28 * 3600, 30 * 3600), (39 * 3600, 41 * 3600)),
    )


def _result(
    trades: tuple[BacktestTrade, ...],
    *,
    bars_evaluated: int = 1000,
    risk_rejection_reasons: dict[str, int] | None = None,
    walk_forward: WalkForwardReport | None = None,
    initial_balance: float = 10_000.0,
) -> BacktestResult:
    plan = _plan()
    performance = build_performance_report(trades, plan, initial_balance=initial_balance)
    return BacktestResult(
        symbol="XAUUSD",
        initial_balance=initial_balance,
        final_balance=initial_balance + sum(trade.profit for trade in trades),
        bars_evaluated=bars_evaluated,
        proposals=len(trades),
        strategy_rejections=0,
        risk_rejections=sum((risk_rejection_reasons or {}).values()),
        trades=trades,
        in_sample=performance.by_split["development"],
        out_of_sample=performance.by_split["out_of_sample"],
        costs=BacktestCosts(),
        risk_rejection_reasons=risk_rejection_reasons or {},
        split_plan=plan,
        performance=performance,
        walk_forward=walk_forward,
        data_quality={"m5_bars": 50000, "m5_missing_bars": 0},
    )


def _sound_walk_forward() -> WalkForwardReport:
    from backtesting.models import BacktestMetrics

    metrics = tuple(
        BacktestMetrics(
            trades=10, wins=6, losses=4, breakeven=0,
            net_profit=20.0, win_rate=0.6, profit_factor=1.8,
            maximum_drawdown=40.0, expectancy=2.0,
        )
        for _ in range(4)
    )
    return WalkForwardReport(
        folds=tuple(WalkForwardResult(item, 0, 100) for item in metrics),
        positive_expectancy_folds=4,
        drawdown_controlled_folds=4,
        consistency_passed=True,
        aggregate=metrics[0],
        maximum_drawdown_fraction=0.05,
    )


def test_validation_fails_on_negative_expectancy_and_kill_switch() -> None:
    trades = tuple(_trade(index, -6.0, split="development") for index in range(3))
    result = _result(
        trades,
        risk_rejection_reasons={"consecutive_loss_limit_reached": 120},
    )

    report = evaluate_validation(result)

    assert report.verdict == "FAIL"
    assert "total_trades (3 >= 30)" in report.failures
    assert "out_of_sample_trades (0 >= 5)" in report.failures
    assert "overall_expectancy (-6.00 > 0.00 (after costs))" in report.failures
    assert report.diagnostics["kill_switch_rejections"] == 120


def test_validation_passes_for_consistent_positive_expectancy_across_splits() -> None:
    trades = tuple(
        _trade(
            index,
            20.0 if index % 2 == 0 else -10.0,
            split=(
                "development" if index < 28 else "validation" if index < 40 else "out_of_sample"
            ),
        )
        for index in range(60)
    )

    report = evaluate_validation(_result(trades, walk_forward=_sound_walk_forward()))

    assert report.verdict == "PASS"
    assert report.passed
    assert report.failures == ()


def test_validation_fails_when_out_of_sample_expectancy_is_negative() -> None:
    trades = tuple(
        _trade(
            index,
            (20.0 if index % 2 == 0 else -10.0)
            if index < 40
            else (-10.0 if index % 2 == 0 else 8.0),
            split=(
                "development" if index < 28 else "validation" if index < 40 else "out_of_sample"
            ),
        )
        for index in range(60)
    )

    report = evaluate_validation(_result(trades, walk_forward=_sound_walk_forward()))

    assert not report.passed
    assert any("out_of_sample_expectancy" in failure for failure in report.failures)


@pytest.mark.parametrize(
    "kwargs",
    (
        {"minimum_bars": 0},
        {"minimum_total_trades": 0},
        {"maximum_drawdown_fraction": 0.0},
        {"maximum_out_of_sample_drawdown_fraction": 1.5},
        {"minimum_walk_forward_folds": -1},
    ),
)
def test_criteria_reject_invalid_values(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        ValidationCriteria(**kwargs)


def test_default_criteria_are_deterministic() -> None:
    assert DEFAULT_VALIDATION_CRITERIA.minimum_out_of_sample_trades == 5
    assert DEFAULT_VALIDATION_CRITERIA.maximum_drawdown_fraction == 0.05
    assert DEFAULT_VALIDATION_CRITERIA.minimum_walk_forward_folds == 3
