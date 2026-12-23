from __future__ import annotations

from dataclasses import replace

from intelligence.models import Direction, SweepKind, TrendDirection, TrendSnapshot
from config.strategy_config import DEFAULT_STRATEGY_CONFIG
from strategy.icc_amd import AMDPhase, ICCPhase, evaluate_icc_amd
from strategy.strategy_engine import StrategyContext, StrategyEngine
from tests.strategy_helpers import make_report


def _context(report):
    return StrategyContext(
        price=2000.0,
        spread_points=15,
        server_time=report.timeframes["H1"].candles[-1].time,
    )


def test_complete_icc_amd_sequence_for_bullish() -> None:
    report = make_report(Direction.BULLISH, 2000.0)
    sequence = evaluate_icc_amd(report, Direction.BULLISH, 2000.0, DEFAULT_STRATEGY_CONFIG)
    assert sequence.complete is True
    assert sequence.phase is ICCPhase.CONTINUATION
    assert sequence.amd_phase is AMDPhase.DISTRIBUTION
    assert sequence.entry_model == "M15_AMD_FVG_REFINEMENT"
    assert sequence.reasons == ()
    assert sequence.indication_liquidity == (2020.0,)


def test_complete_icc_amd_sequence_for_bearish() -> None:
    report = make_report(Direction.BEARISH, 2000.0)
    sequence = evaluate_icc_amd(report, Direction.BEARISH, 2000.0, DEFAULT_STRATEGY_CONFIG)
    assert sequence.complete is True
    assert sequence.phase is ICCPhase.CONTINUATION
    assert sequence.entry_model == "M15_AMD_FVG_REFINEMENT"


def test_missing_indication_liquidity_target_blocks_proposal() -> None:
    report = make_report(Direction.BULLISH, 2000.0)
    setup = report.timeframes["H1"]
    report = replace(
        report,
        timeframes={**report.timeframes, "H1": replace(setup, equal_levels=())},
        higher_timeframe_levels=(),
    )
    sequence = evaluate_icc_amd(report, Direction.BULLISH, 2000.0, DEFAULT_STRATEGY_CONFIG)
    assert sequence.complete is False
    assert "indication_liquidity_target_missing" in sequence.reasons
    result = StrategyEngine().evaluate(report, _context(report))
    assert result.proposals == ()
    assert "icc_sequence_incomplete" in result.rejected[0].reasons


def test_wrong_sweep_direction_breaks_correction_phase() -> None:
    report = make_report(Direction.BULLISH, 2000.0)
    setup = report.timeframes["H1"]
    wrong = replace(setup.sweeps[0], kind=SweepKind.BUY_SIDE)
    report.timeframes["H1"] = replace(setup, sweeps=(wrong,))
    sequence = evaluate_icc_amd(report, Direction.BULLISH, 2000.0, DEFAULT_STRATEGY_CONFIG)
    assert sequence.complete is False
    assert "correction_liquidity_sweep_missing" in sequence.reasons
    assert sequence.phase is ICCPhase.INDICATION


def test_displacement_before_sweep_is_rejected() -> None:
    report = make_report(Direction.BULLISH, 2000.0)
    setup = report.timeframes["H1"]
    report.timeframes["H1"] = replace(
        setup,
        sweeps=(replace(setup.sweeps[0], time=20),),
        displacements=(replace(setup.displacements[0], time=10),),
    )
    sequence = evaluate_icc_amd(report, Direction.BULLISH, 2000.0, DEFAULT_STRATEGY_CONFIG)
    assert "correction_displacement_before_sweep" in sequence.reasons


def test_m15_amd_confirmation_required() -> None:
    report = make_report(Direction.BULLISH, 2000.0)
    m15 = report.timeframes["M15"]
    report.timeframes["M15"] = replace(
        m15,
        trend=TrendSnapshot(TrendDirection.RANGING, (), (), 0, 0),
        structure=(),
    )
    sequence = evaluate_icc_amd(report, Direction.BULLISH, 2000.0, DEFAULT_STRATEGY_CONFIG)
    assert "amd_entry_m15_confirmation_missing" in sequence.reasons
    result = StrategyEngine().evaluate(report, _context(report))
    assert result.proposals == ()
