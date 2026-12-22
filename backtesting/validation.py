from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from backtesting.models import BacktestMetrics, BacktestResult, WalkForwardReport


@dataclass(frozen=True)
class ValidationCriteria:
    minimum_bars: int = 500
    minimum_total_trades: int = 30
    minimum_development_trades: int = 10
    minimum_validation_trades: int = 5
    minimum_out_of_sample_trades: int = 5
    minimum_expectancy: float = 0.0
    minimum_development_expectancy: float = 0.0
    minimum_validation_expectancy: float = 0.0
    minimum_out_of_sample_expectancy: float = 0.0
    maximum_drawdown_fraction: float = 0.05
    maximum_out_of_sample_drawdown_fraction: float = 0.05
    maximum_consecutive_losses: int = 6
    minimum_walk_forward_folds: int = 3
    minimum_consistent_folds: int = 2

    def __post_init__(self) -> None:
        if min(
            self.minimum_bars,
            self.minimum_total_trades,
            self.minimum_development_trades,
            self.minimum_validation_trades,
            self.minimum_out_of_sample_trades,
        ) < 1:
            raise ValueError("sample minimums must be positive")
        if not 0 < self.maximum_drawdown_fraction <= 1:
            raise ValueError("maximum_drawdown_fraction must be in (0, 1]")
        if not 0 < self.maximum_out_of_sample_drawdown_fraction <= 1:
            raise ValueError("maximum_out_of_sample_drawdown_fraction must be in (0, 1]")
        if self.minimum_walk_forward_folds < 0 or self.minimum_consistent_folds < 0:
            raise ValueError("walk-forward fold minimums must not be negative")


@dataclass(frozen=True)
class ValidationCheck:
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class ValidationReport:
    passed: bool
    verdict: str
    checks: tuple[ValidationCheck, ...]
    failures: tuple[str, ...]
    criteria: ValidationCriteria
    diagnostics: Mapping[str, object]


DEFAULT_VALIDATION_CRITERIA = ValidationCriteria()
_EMPTY = BacktestMetrics(0, 0, 0, 0, 0.0, 0.0, None, 0.0)


def evaluate_validation(
    result: BacktestResult,
    criteria: ValidationCriteria = DEFAULT_VALIDATION_CRITERIA,
) -> ValidationReport:
    checks: list[ValidationCheck] = []
    performance = result.performance
    splits = performance.by_split if performance else {}
    development = splits.get("development", result.in_sample if "validation" not in splits else _EMPTY)
    validation = splits.get("validation", _EMPTY)
    out_of_sample = splits.get("out_of_sample", result.out_of_sample)
    overall = performance.overall if performance else _EMPTY
    walk_forward = result.walk_forward
    drawdown_limit = result.initial_balance * criteria.maximum_drawdown_fraction
    oos_drawdown_limit = (
        result.initial_balance * criteria.maximum_out_of_sample_drawdown_fraction
    )
    kill_switch_rejections = result.risk_rejection_reasons.get(
        "consecutive_loss_limit_reached", 0
    )

    def add(name: str, passed: bool, detail: str) -> None:
        checks.append(ValidationCheck(name=name, passed=passed, detail=detail))

    add(
        "bars_evaluated",
        result.bars_evaluated >= criteria.minimum_bars,
        f"{result.bars_evaluated} >= {criteria.minimum_bars}",
    )
    add(
        "total_trades",
        len(result.trades) >= criteria.minimum_total_trades,
        f"{len(result.trades)} >= {criteria.minimum_total_trades}",
    )
    for label, metrics, minimum in (
        ("development", development, criteria.minimum_development_trades),
        ("validation", validation, criteria.minimum_validation_trades),
        ("out_of_sample", out_of_sample, criteria.minimum_out_of_sample_trades),
    ):
        add(
            f"{label}_trades",
            metrics.trades >= minimum,
            f"{metrics.trades} >= {minimum}",
        )
    for label, metrics, minimum in (
        ("overall", overall, criteria.minimum_expectancy),
        ("development", development, criteria.minimum_development_expectancy),
        ("validation", validation, criteria.minimum_validation_expectancy),
        ("out_of_sample", out_of_sample, criteria.minimum_out_of_sample_expectancy),
    ):
        add(
            f"{label}_expectancy",
            metrics.expectancy > minimum if metrics.trades else False,
            f"{metrics.expectancy:.2f} > {minimum:.2f} (after costs)",
        )
    add(
        "total_drawdown",
        overall.maximum_drawdown <= drawdown_limit,
        f"{overall.maximum_drawdown:.2f} <= {drawdown_limit:.2f}",
    )
    add(
        "out_of_sample_drawdown",
        out_of_sample.maximum_drawdown <= oos_drawdown_limit,
        f"{out_of_sample.maximum_drawdown:.2f} <= {oos_drawdown_limit:.2f}",
    )
    add(
        "consecutive_losses",
        overall.max_consecutive_losses <= criteria.maximum_consecutive_losses,
        f"{overall.max_consecutive_losses} <= {criteria.maximum_consecutive_losses}",
    )
    costs_modeled = (
        result.costs.commission_per_lot > 0
        and result.costs.slippage_points > 0
        and result.data_quality.get("m5_missing_bars", 0) == 0
        and len(result.data_quality) > 0
    )
    add("transaction_costs_and_data", costs_modeled, "commission/slippage/spread/swap and M5 continuity")
    fold_count = len(walk_forward.folds) if walk_forward else 0
    add(
        "walk_forward_folds",
        fold_count >= criteria.minimum_walk_forward_folds,
        f"{fold_count} >= {criteria.minimum_walk_forward_folds}",
    )
    add(
        "walk_forward_consistency",
        bool(
            walk_forward
            and walk_forward.consistency_passed
            and walk_forward.positive_expectancy_folds >= criteria.minimum_consistent_folds
        ),
        (
            f"positive={walk_forward.positive_expectancy_folds} "
            f"controlled={walk_forward.drawdown_controlled_folds}/{fold_count}"
            if walk_forward
            else "no walk-forward report"
        ),
    )

    failures = tuple(
        f"{check.name} ({check.detail})" for check in checks if not check.passed
    )
    return ValidationReport(
        passed=not failures,
        verdict="PASS" if not failures else "FAIL",
        checks=tuple(checks),
        failures=failures,
        criteria=criteria,
        diagnostics={
            "kill_switch_rejections": kill_switch_rejections,
            "commission_per_lot": result.costs.commission_per_lot,
            "slippage_points": result.costs.slippage_points,
            "swap_long_per_lot": result.costs.swap_long_per_lot,
            "swap_short_per_lot": result.costs.swap_short_per_lot,
            "total_commission": overall.total_commission,
            "total_slippage": overall.total_slippage,
            "total_swap": overall.total_swap,
            "total_spread": overall.total_spread,
            "total_transaction_costs": overall.total_transaction_costs,
            "risk_rejection_reasons": dict(result.risk_rejection_reasons),
            "strategy_rejection_reasons": dict(result.strategy_rejection_reasons),
            "data_quality": dict(result.data_quality),
            "walk_forward": _walk_forward_diagnostics(walk_forward),
        },
    )


def _walk_forward_diagnostics(
    report: WalkForwardReport | None,
) -> Mapping[str, object]:
    if report is None:
        return {}
    return {
        "folds": len(report.folds),
        "positive_expectancy_folds": report.positive_expectancy_folds,
        "drawdown_controlled_folds": report.drawdown_controlled_folds,
        "fold_expectancies": [round(item.metrics.expectancy, 2) for item in report.folds],
        "consistency_passed": report.consistency_passed,
    }
