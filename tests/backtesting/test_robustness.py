from __future__ import annotations

import pytest

from backtesting.models import BacktestCosts
from backtesting.robustness import (
    CostScenario,
    RobustnessOutcome,
    RobustnessReport,
    _shocked_costs,
    _validate_cost_scenario,
)


def test_cost_scenario_rejects_negative_shocks() -> None:
    with pytest.raises(ValueError):
        _validate_cost_scenario(CostScenario("bad_spread", spread_floor_points=-1))
    with pytest.raises(ValueError):
        _validate_cost_scenario(CostScenario("bad_slippage", slippage_points=-1.0))
    with pytest.raises(ValueError):
        _validate_cost_scenario(CostScenario("bad_commission", commission_per_lot=-1.0))
    with pytest.raises(ValueError):
        _validate_cost_scenario(CostScenario("bad_swap", swap_multiplier=-1.0))


def test_shocked_costs_override_only_selected_fields() -> None:
    base = BacktestCosts(7.0, 10.0, 12.6, 4.6, 2)

    assert _shocked_costs(CostScenario("baseline"), base) == base
    shocked = _shocked_costs(
        CostScenario(
            "stress",
            slippage_points=25.0,
            commission_per_lot=14.0,
            swap_multiplier=3.0,
        ),
        base,
    )
    assert shocked.commission_per_lot == 14.0
    assert shocked.slippage_points == 25.0
    assert shocked.swap_long_per_lot == pytest.approx(37.8)
    assert shocked.swap_short_per_lot == pytest.approx(13.8)
    assert shocked.triple_swap_weekday == 2


def test_robustness_report_requires_every_scenario_to_pass() -> None:
    passing = RobustnessOutcome(
        "pass", "PASS", (), 10, 10.0, 1.0, 5.0, 2.0, {}, 3, 3, 3
    )
    failing = RobustnessOutcome(
        "fail", "FAIL", ("overall_expectancy",), 10, -10.0, -1.0, 5.0, 2.0, {}, 1, 3, 3
    )

    report = RobustnessReport(
        cost_scenarios=(passing, failing),
        split_scenarios=(passing,),
        baseline_passed=True,
        all_costs_passed=False,
        all_splits_passed=True,
        total_scenarios=3,
        passed_scenarios=2,
    )

    assert not report.robust
    assert report.to_dict()["passed_scenarios"] == 2
    assert report.to_dict()["cost_scenarios"][1]["failures"] == ["overall_expectancy"]
