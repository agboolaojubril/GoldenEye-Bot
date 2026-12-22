from __future__ import annotations

from config.strategy_config import DEFAULT_STRATEGY_CONFIG
from ai.advisor import AdvisoryEngine
from ai.models import DISCLAIMER
from backtesting.robustness import RobustnessOutcome, RobustnessReport
from backtesting.validation import DEFAULT_VALIDATION_CRITERIA, ValidationReport
from risk.models import ApprovedTrade, RejectedTrade
from strategy.strategy_engine import StrategyContext, StrategyEngine
from tests.strategy_helpers import make_report


def _context(report):
    return StrategyContext(
        price=2000.0,
        spread_points=15,
        server_time=report.timeframes["H1"].candles[-1].time,
    )


def _proposal(report):
    result = StrategyEngine(DEFAULT_STRATEGY_CONFIG).evaluate(report, _context(report))
    assert result.proposals
    return result.proposals[0]


def test_market_advisory_is_blocked_when_monitoring_unhealthy() -> None:
    report = make_report("BULLISH", 2000.0)
    result = StrategyEngine(DEFAULT_STRATEGY_CONFIG).evaluate(report, _context(report))

    advisory = AdvisoryEngine().interpret_market(
        symbol="XAUUSD",
        report=report,
        strategy_result=result,
        risk_approvals=(),
        risk_rejections=(),
        health_ok=False,
        emergency_stop_active=True,
        spread_points=15,
        generated_at=1000,
    )

    assert advisory.health_ok is False
    assert advisory.deployment_ready is False
    assert advisory.disclaimer == DISCLAIMER
    assert {note.category for note in advisory.notes} == {"data", "risk"}
    assert all(note.severity == "blocked" for note in advisory.notes)


def test_market_advisory_cites_verified_values_only() -> None:
    report = make_report("BULLISH", 2000.0)
    result = StrategyEngine(DEFAULT_STRATEGY_CONFIG).evaluate(report, _context(report))

    advisory = AdvisoryEngine().interpret_market(
        symbol="XAUUSD",
        report=report,
        strategy_result=result,
        risk_approvals=(),
        risk_rejections=(
            RejectedTrade(_proposal(report), ("daily_loss_limit_reached",)),
        ),
        health_ok=True,
        emergency_stop_active=False,
        spread_points=15,
        generated_at=1000,
    )

    assert advisory.health_ok is True
    assert advisory.deployment_ready is False
    market_note = next(note for note in advisory.notes if note.category == "market")
    assert market_note.evidence["h1_atr"] == report.timeframes["H1"].volatility.latest_atr
    risk_note = [note for note in advisory.notes if note.category == "risk"][-1]
    assert risk_note.evidence["rejection_reasons"] == {"daily_loss_limit_reached": 1}
    assert "no trade" in risk_note.message.lower()


def test_market_advisory_reports_risk_approval_without_order_authority() -> None:
    report = make_report("BULLISH", 2000.0)
    proposal = _proposal(report)
    approval = ApprovedTrade(
        proposal=proposal,
        lot_size=0.01,
        risk_amount=7.45,
        stop_distance=5.0,
    )

    advisory = AdvisoryEngine().interpret_market(
        symbol="XAUUSD",
        report=report,
        strategy_result=StrategyEngine(DEFAULT_STRATEGY_CONFIG).evaluate(
            report, _context(report)
        ),
        risk_approvals=(approval,),
        risk_rejections=(),
        health_ok=True,
        emergency_stop_active=False,
        spread_points=15,
        generated_at=1000,
    )

    risk_note = next(note for note in advisory.notes if note.category == "risk")
    assert risk_note.evidence["approvals"][0]["lot_size"] == 0.01
    assert risk_note.evidence["approvals"][0]["risk_amount"] == 7.45
    assert advisory.deployment_ready is False


def test_validation_advisory_reports_failures_and_never_authorizes_deployment() -> None:
    validation = ValidationReport(
        passed=True,
        verdict="PASS",
        checks=(),
        failures=(),
        criteria=DEFAULT_VALIDATION_CRITERIA,
        diagnostics={"total_transaction_costs": 17.70},
    )
    failed = RobustnessOutcome(
        "spread_30pts", "FAIL", ("validation_expectancy",), 46, 64.0, 1.39, 49.0, 22.0, {}, 4, 5, 5
    )
    robustness = RobustnessReport(
        cost_scenarios=(failed,),
        split_scenarios=(),
        baseline_passed=True,
        all_costs_passed=False,
        all_splits_passed=True,
        total_scenarios=1,
        passed_scenarios=0,
    )

    advisory = AdvisoryEngine().interpret_validation(
        symbol="XAUUSD",
        validation_report=validation,
        robustness_report=robustness,
        generated_at=1000,
    )

    assert advisory.deployment_ready is False
    assert advisory.notes[1].evidence["failed_scenarios"][0]["name"] == "spread_30pts"
    assert advisory.notes[-1].severity == "blocked"
