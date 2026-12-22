from __future__ import annotations

from typing import Callable

from backtesting.backtest_engine import BacktestEngine
from backtesting.data import HistoricalDataset, decision_times_for_dataset
from backtesting.metrics import walk_forward_summary
from backtesting.models import (
    DatasetPlan,
    SplitWindow,
    WalkForwardFold,
    WalkForwardReport,
    WalkForwardResult,
)
from backtesting.splits import build_walk_forward_folds


def run_walk_forward(
    engine_factory: Callable[[], BacktestEngine],
    dataset: HistoricalDataset,
    *,
    folds: tuple[WalkForwardFold, ...] | None = None,
    maximum_drawdown_fraction: float = 0.05,
) -> WalkForwardReport:
    decision_times = decision_times_for_dataset(dataset.candles, engine_factory().warmup_candles)
    selected = folds or build_walk_forward_folds(decision_times)
    results: list[WalkForwardResult] = []
    for fold in selected:
        plan = DatasetPlan(
            windows=(
                SplitWindow(
                    name="test",
                    start=fold.test_start,
                    end=fold.test_end,
                    bars=sum(fold.test_start <= moment <= fold.test_end for moment in decision_times),
                ),
            ),
            embargo_seconds=0,
            embargo_gaps=(),
        )
        engine = engine_factory()
        report = engine.run(
            dataset.symbol,
            dataset.candles,
            dataset.spec,
            max_bars=None,
            start_time=fold.test_start,
            end_time=fold.test_end,
            split_plan=plan,
        )
        results.append(
            WalkForwardResult(
                metrics=report.performance.overall if report.performance else report.in_sample,
                test_start=fold.test_start,
                test_end=fold.test_end,
            )
        )
    maximum_drawdown = dataset.initial_balance * maximum_drawdown_fraction
    positive, controlled, consistency, aggregate = walk_forward_summary(
        tuple(item.metrics for item in results), maximum_drawdown
    )
    return WalkForwardReport(
        folds=tuple(results),
        positive_expectancy_folds=positive,
        drawdown_controlled_folds=controlled,
        consistency_passed=consistency,
        aggregate=aggregate,
        maximum_drawdown_fraction=maximum_drawdown_fraction,
    )
