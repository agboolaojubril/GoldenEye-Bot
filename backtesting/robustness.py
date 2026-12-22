from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable

from backtesting.backtest_engine import BacktestEngine
from backtesting.broker_hours import BrokerHours
from backtesting.data import HistoricalDataset, decision_times_for_dataset
from backtesting.models import BacktestCosts, BacktestResult, DatasetPlan, WalkForwardFold
from backtesting.splits import build_dataset_plan, build_walk_forward_folds
from backtesting.validation import evaluate_validation
from backtesting.walk_forward import run_walk_forward
from connection.account_manager import SymbolSpec


@dataclass(frozen=True)
class CostScenario:
    name: str
    spread_floor_points: int = 0
    slippage_points: float | None = None
    commission_per_lot: float | None = None
    swap_multiplier: float = 1.0


@dataclass(frozen=True)
class SplitScenario:
    name: str
    fractions: tuple[float, float, float] = (0.50, 0.25, 0.25)
    embargo_hours: int = 48


@dataclass(frozen=True)
class RobustnessOutcome:
    name: str
    verdict: str
    failures: tuple[str, ...]
    trades: int
    net_profit: float
    expectancy: float
    maximum_drawdown: float
    total_transaction_costs: float
    split_expectancies: dict[str, float]
    walk_forward_positive: int
    walk_forward_controlled: int
    walk_forward_folds: int

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "verdict": self.verdict,
            "failures": list(self.failures),
            "trades": self.trades,
            "net_profit": self.net_profit,
            "expectancy": self.expectancy,
            "maximum_drawdown": self.maximum_drawdown,
            "total_transaction_costs": self.total_transaction_costs,
            "split_expectancies": self.split_expectancies,
            "walk_forward_positive": self.walk_forward_positive,
            "walk_forward_controlled": self.walk_forward_controlled,
            "walk_forward_folds": self.walk_forward_folds,
        }


@dataclass(frozen=True)
class RobustnessReport:
    cost_scenarios: tuple[RobustnessOutcome, ...]
    split_scenarios: tuple[RobustnessOutcome, ...]
    baseline_passed: bool
    all_costs_passed: bool
    all_splits_passed: bool
    total_scenarios: int
    passed_scenarios: int

    @property
    def robust(self) -> bool:
        return self.baseline_passed and self.total_scenarios == self.passed_scenarios

    def to_dict(self) -> dict[str, object]:
        return {
            "baseline_passed": self.baseline_passed,
            "all_costs_passed": self.all_costs_passed,
            "all_splits_passed": self.all_splits_passed,
            "robust": self.robust,
            "total_scenarios": self.total_scenarios,
            "passed_scenarios": self.passed_scenarios,
            "cost_scenarios": [item.to_dict() for item in self.cost_scenarios],
            "split_scenarios": [item.to_dict() for item in self.split_scenarios],
        }


DEFAULT_COST_SCENARIOS: tuple[CostScenario, ...] = (
    CostScenario("baseline"),
    CostScenario("spread_30pts", spread_floor_points=30),
    CostScenario("spread_45pts", spread_floor_points=45),
    CostScenario("slippage_20pts", slippage_points=20.0),
    CostScenario("slippage_35pts", slippage_points=35.0),
    CostScenario("commission_14usd", commission_per_lot=14.0),
    CostScenario("swap_x3", swap_multiplier=3.0),
    CostScenario(
        "combined_stress",
        spread_floor_points=35,
        slippage_points=25.0,
        commission_per_lot=14.0,
        swap_multiplier=3.0,
    ),
)

DEFAULT_SPLIT_SCENARIOS: tuple[SplitScenario, ...] = (
    SplitScenario("baseline"),
    SplitScenario("early_out_of_sample", fractions=(0.60, 0.20, 0.20)),
    SplitScenario("equal_thirds", fractions=(0.34, 0.33, 0.33), embargo_hours=72),
    SplitScenario("wide_embargo_168h", embargo_hours=168),
)


def _validate_cost_scenario(scenario: CostScenario) -> None:
    if scenario.spread_floor_points < 0:
        raise ValueError("spread_floor_points must not be negative")
    if scenario.slippage_points is not None and scenario.slippage_points < 0:
        raise ValueError("slippage_points must not be negative")
    if scenario.commission_per_lot is not None and scenario.commission_per_lot < 0:
        raise ValueError("commission_per_lot must not be negative")
    if scenario.swap_multiplier < 0:
        raise ValueError("swap_multiplier must not be negative")


def _baseline_costs(spec: SymbolSpec) -> BacktestCosts:
    return BacktestCosts(
        swap_long_per_lot=spec.swap_long_cost_per_lot or 12.6,
        swap_short_per_lot=spec.swap_short_cost_per_lot or 4.6,
    )


def _shocked_costs(scenario: CostScenario, baseline: BacktestCosts) -> BacktestCosts:
    return BacktestCosts(
        commission_per_lot=(
            baseline.commission_per_lot
            if scenario.commission_per_lot is None
            else scenario.commission_per_lot
        ),
        slippage_points=(
            baseline.slippage_points
            if scenario.slippage_points is None
            else scenario.slippage_points
        ),
        swap_long_per_lot=baseline.swap_long_per_lot * scenario.swap_multiplier,
        swap_short_per_lot=baseline.swap_short_per_lot * scenario.swap_multiplier,
        triple_swap_weekday=baseline.triple_swap_weekday,
    )


def _outcome(name: str, result: BacktestResult) -> RobustnessOutcome:
    report = evaluate_validation(result)
    overall = result.performance.overall if result.performance else result.in_sample
    walk_forward = result.walk_forward
    return RobustnessOutcome(
        name=name,
        verdict=report.verdict,
        failures=report.failures,
        trades=overall.trades,
        net_profit=overall.net_profit,
        expectancy=overall.expectancy,
        maximum_drawdown=overall.maximum_drawdown,
        total_transaction_costs=overall.total_transaction_costs,
        split_expectancies={
            label: metrics.expectancy
            for label, metrics in (result.performance.by_split.items() if result.performance else ())
        },
        walk_forward_positive=walk_forward.positive_expectancy_folds if walk_forward else 0,
        walk_forward_controlled=walk_forward.drawdown_controlled_folds if walk_forward else 0,
        walk_forward_folds=len(walk_forward.folds) if walk_forward else 0,
    )


def _evaluate_scenario(
    name: str,
    dataset: HistoricalDataset,
    broker_hours: BrokerHours,
    costs: BacktestCosts,
    analysis_cache: dict[int, object],
    max_decisions: int,
    split_plan: DatasetPlan | None,
    embargo_hours: int,
    folds: tuple[WalkForwardFold, ...] | None,
) -> RobustnessOutcome:
    factory: Callable[[], BacktestEngine] = lambda: BacktestEngine(  # noqa: E731
        initial_balance=dataset.initial_balance,
        costs=costs,
        broker_hours=broker_hours,
        embargo_hours=embargo_hours,
        analysis_cache=analysis_cache,
    )
    result = factory().run(
        dataset.symbol,
        dataset.candles,
        dataset.spec,
        max_bars=max_decisions,
        split_plan=split_plan,
    )
    walk_forward = run_walk_forward(factory, dataset, folds=folds) if folds else None
    result = replace(result, walk_forward=walk_forward)
    return _outcome(name, result)


def run_robustness(
    dataset: HistoricalDataset,
    *,
    broker_hours: BrokerHours | None = None,
    max_decisions: int = 6000,
    analysis_cache: dict[int, object] | None = None,
    cost_scenarios: tuple[CostScenario, ...] = DEFAULT_COST_SCENARIOS,
    split_scenarios: tuple[SplitScenario, ...] = DEFAULT_SPLIT_SCENARIOS,
) -> RobustnessReport:
    if max_decisions < 1:
        raise ValueError("max_decisions must be positive")
    for scenario in cost_scenarios:
        _validate_cost_scenario(scenario)

    hours = broker_hours or BrokerHours()
    cache: dict[int, object] = {} if analysis_cache is None else analysis_cache
    decision_times = decision_times_for_dataset(dataset.candles, 50)
    base_folds = build_walk_forward_folds(decision_times)
    baseline_costs = _baseline_costs(dataset.spec)

    cost_outcomes: list[RobustnessOutcome] = []
    for scenario in cost_scenarios:
        shocked_dataset = replace(
            dataset,
            spec=replace(
                dataset.spec,
                spread_points=max(dataset.spec.spread_points, scenario.spread_floor_points),
            ),
        )
        cost_outcomes.append(
            _evaluate_scenario(
                scenario.name,
                shocked_dataset,
                hours,
                _shocked_costs(scenario, baseline_costs),
                cache,
                max_decisions,
                None,
                48,
                base_folds,
            )
        )

    split_outcomes: list[RobustnessOutcome] = []
    for scenario in split_scenarios:
        selected = decision_times[-max_decisions:]
        plan = build_dataset_plan(
            selected,
            fractions=scenario.fractions,
            embargo_hours=scenario.embargo_hours,
        )
        folds = build_walk_forward_folds(decision_times, embargo_hours=scenario.embargo_hours)
        split_outcomes.append(
            _evaluate_scenario(
                scenario.name,
                dataset,
                hours,
                baseline_costs,
                cache,
                max_decisions,
                plan,
                scenario.embargo_hours,
                folds,
            )
        )

    all_costs_passed = all(item.verdict == "PASS" for item in cost_outcomes)
    all_splits_passed = all(item.verdict == "PASS" for item in split_outcomes)
    total = len(cost_outcomes) + len(split_outcomes)
    passed = sum(item.verdict == "PASS" for item in cost_outcomes + split_outcomes)
    baseline_passed = cost_outcomes[0].verdict == "PASS" if cost_outcomes else False
    return RobustnessReport(
        cost_scenarios=tuple(cost_outcomes),
        split_scenarios=tuple(split_outcomes),
        baseline_passed=baseline_passed,
        all_costs_passed=all_costs_passed,
        all_splits_passed=all_splits_passed,
        total_scenarios=total,
        passed_scenarios=passed,
    )
