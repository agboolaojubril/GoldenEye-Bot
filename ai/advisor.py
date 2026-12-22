from __future__ import annotations

from collections import Counter

from ai.models import AdvisoryNote, AdvisoryReport
from backtesting.robustness import RobustnessReport
from config.strategy_config import DEFAULT_STRATEGY_CONFIG
from backtesting.validation import ValidationReport
from intelligence.models import IntelligenceReport
from risk.models import ApprovedTrade, RejectedTrade
from strategy.models import StrategyResult


class AdvisoryEngine:
    def interpret_market(
        self,
        *,
        symbol: str,
        report: IntelligenceReport,
        strategy_result: StrategyResult,
        risk_approvals: tuple[ApprovedTrade, ...],
        risk_rejections: tuple[RejectedTrade, ...],
        health_ok: bool,
        emergency_stop_active: bool,
        spread_points: int,
        generated_at: int,
    ) -> AdvisoryReport:
        notes: list[AdvisoryNote] = []
        if not health_ok:
            notes.append(
                AdvisoryNote(
                    "data",
                    "blocked",
                    "Verified market data is unavailable or stale; no directional interpretation is issued.",
                )
            )
        if emergency_stop_active:
            notes.append(
                AdvisoryNote(
                    "risk",
                    "blocked",
                    "Persistent emergency stop is active; risk and execution veto all proposals.",
                )
            )

        if health_ok:
            h1 = report.timeframes.get("H1")
            h4 = report.timeframes.get("H4")
            notes.append(
                AdvisoryNote(
                    "market",
                    "info",
                    "Confirmed-candle trend and volatility context (no forming-candle estimate).",
                    {
                        "h1_trend": h1.trend.direction.value if h1 else None,
                        "h1_volatility": h1.volatility.regime.value if h1 else None,
                        "h1_atr": h1.volatility.latest_atr if h1 else None,
                        "h4_trend": h4.trend.direction.value if h4 else None,
                    },
                )
            )
            notes.append(
                AdvisoryNote(
                    "market",
                    "info" if spread_points <= 45 else "caution",
                    f"Observed spread is {spread_points} points.",
                    {
                        "spread_points": spread_points,
                        "maximum_strategy_spread": DEFAULT_STRATEGY_CONFIG.maximum_spread_points,
                    },
                )
            )
            if strategy_result.proposals:
                best = max(strategy_result.proposals, key=lambda item: item.score)
                notes.append(
                    AdvisoryNote(
                        "strategy",
                        "info",
                        f"{len(strategy_result.proposals)} strategy proposal(s); highest score {best.score}.",
                        {
                            "direction": best.direction.value,
                            "entry": best.entry,
                            "stop_loss": best.stop_loss,
                            "take_profit": best.take_profit,
                            "risk_reward": best.risk_reward,
                            "score": best.score,
                        },
                    )
                )
            else:
                reasons = Counter(reason for item in strategy_result.rejected for reason in item.reasons)
                notes.append(
                    AdvisoryNote(
                        "strategy",
                        "info",
                        "No strategy proposal met the confirmation gates.",
                        {"rejection_reasons": dict(reasons)},
                    )
                )
            if risk_approvals:
                notes.append(
                    AdvisoryNote(
                        "risk",
                        "caution",
                        f"{len(risk_approvals)} risk approval(s) in analysis-only mode; no order is sent.",
                        {
                            "approvals": [
                                {
                                    "direction": item.proposal.direction.value,
                                    "lot_size": item.lot_size,
                                    "risk_amount": item.risk_amount,
                                    "stop_distance": item.stop_distance,
                                }
                                for item in risk_approvals
                            ],
                            "rejection_reasons": dict(
                                Counter(
                                    reason
                                    for item in risk_rejections
                                    for reason in item.reasons
                                )
                            ),
                        },
                    )
                )
            else:
                notes.append(
                    AdvisoryNote(
                        "risk",
                        "info",
                        "No trade was approved by the independent risk engine.",
                        {
                            "rejection_reasons": dict(
                                Counter(
                                    reason
                                    for item in risk_rejections
                                    for reason in item.reasons
                                )
                            ),
                        },
                    )
                )

        return AdvisoryReport(
            symbol=symbol,
            generated_at=generated_at,
            notes=tuple(notes),
            health_ok=health_ok and not emergency_stop_active,
            deployment_ready=False,
        )

    def interpret_validation(
        self,
        *,
        symbol: str,
        validation_report: ValidationReport,
        robustness_report: RobustnessReport | None,
        generated_at: int,
    ) -> AdvisoryReport:
        notes = [
            AdvisoryNote(
                "validation",
                "info" if validation_report.passed else "caution",
                f"Stage 9 validation verdict: {validation_report.verdict}.",
                {
                    "verdict": validation_report.verdict,
                    "failures": list(validation_report.failures),
                    "diagnostics": dict(validation_report.diagnostics),
                },
            )
        ]
        if robustness_report is not None:
            notes.append(
                AdvisoryNote(
                    "validation",
                    "info" if robustness_report.robust else "caution",
                    f"Cost and split robustness: {robustness_report.passed_scenarios}/"
                    f"{robustness_report.total_scenarios} scenarios passed "
                    f"(robust={robustness_report.robust}).",
                    {
                        "robust": robustness_report.robust,
                        "all_costs_passed": robustness_report.all_costs_passed,
                        "all_splits_passed": robustness_report.all_splits_passed,
                        "passed_scenarios": robustness_report.passed_scenarios,
                        "total_scenarios": robustness_report.total_scenarios,
                        "failed_scenarios": [
                            {
                                "name": item.name,
                                "failures": list(item.failures),
                            }
                            for item in robustness_report.cost_scenarios
                            + robustness_report.split_scenarios
                            if item.verdict != "PASS"
                        ],
                    },
                )
            )
        notes.append(
            AdvisoryNote(
                "risk",
                "blocked",
                "Historical validation never authorizes autonomous trading; forward demo evidence "
                "and explicit live gates are still required.",
            )
        )
        return AdvisoryReport(
            symbol=symbol,
            generated_at=generated_at,
            notes=tuple(notes),
            health_ok=True,
            deployment_ready=False,
        )
