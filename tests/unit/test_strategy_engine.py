from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone

from intelligence.models import TrendDirection, TrendSnapshot, VolatilityRegime
from intelligence.session_behaviour import session_for_time
from intelligence.setup_scoring import score_setup
from config.strategy_config import DEFAULT_STRATEGY_CONFIG
from strategy.models import Direction, SetupProposal
from strategy.strategy_engine import StrategyContext, StrategyEngine
from tests.strategy_helpers import make_report, make_timeframe


def _context(report, **kwargs):
    defaults = {
        "price": 2000.0,
        "spread_points": 15,
        "server_time": report.timeframes["H1"].candles[-1].time,
    }
    defaults.update(kwargs)
    return StrategyContext(**defaults)


def test_score_setup_counts_every_checkpoint() -> None:
    breakdown = score_setup(
        higher_timeframe_aligned=True,
        liquidity_sweep=True,
        structure_confirmation=True,
        displacement_confirmation=True,
        retracement_area=True,
        lower_timeframe_confirmation=True,
        entry_refinement=True,
        risk_reward_ok=True,
    )
    assert breakdown.score == 100
    assert len(breakdown.confirmations) == 8
    assert breakdown.missing == ()


def test_bullish_setup_produces_structured_proposal() -> None:
    report = make_report("BULLISH", 2000.0)
    result = StrategyEngine().evaluate(report, _context(report))

    assert len(result.proposals) == 1
    proposal: SetupProposal = result.proposals[0]
    assert proposal.symbol == "XAUUSD"
    assert proposal.direction.value == "BULLISH"
    assert proposal.score == 100
    assert proposal.entry == 2000.0
    assert proposal.stop_loss < proposal.entry
    assert proposal.take_profit > proposal.entry
    assert proposal.risk_reward >= 2.0
    assert proposal.session == "LONDON"
    assert proposal.volatility_regime == "NORMAL"


def test_bearish_setup_produces_structured_proposal() -> None:
    report = make_report("BEARISH", 2000.0)
    result = StrategyEngine().evaluate(report, _context(report))

    assert len(result.proposals) == 1
    proposal = result.proposals[0]
    assert proposal.direction.value == "BEARISH"
    assert proposal.stop_loss > proposal.entry
    assert proposal.take_profit < proposal.entry
    assert proposal.risk_reward >= 2.0


def test_higher_timeframe_conflict_is_rejected() -> None:
    report = make_report("BULLISH", 2000.0)
    report.timeframes["H4"] = replace(
        report.timeframes["H4"],
        trend=TrendSnapshot(TrendDirection.BEARISH, (), (), 0, 2),
    )
    result = StrategyEngine().evaluate(report, _context(report))

    assert result.proposals == ()
    assert len(result.rejected) == 2
    assert all(
        rejection.reasons == ("higher_timeframe_conflict",)
        for rejection in result.rejected
    )


def test_wide_spread_is_rejected() -> None:
    report = make_report("BULLISH", 2000.0)
    result = StrategyEngine().evaluate(report, _context(report, spread_points=51))

    assert result.rejected[0].reasons == ("spread_too_wide",)


def test_disallowed_session_is_rejected() -> None:
    report = make_report("BULLISH", 2000.0)
    closed_at = int(datetime(2026, 12, 21, 23, 30, tzinfo=timezone.utc).timestamp())
    result = StrategyEngine().evaluate(report, _context(report, session=session_for_time(closed_at)))

    assert result.rejected[0].reasons == ("session_not_allowed",)


def test_high_volatility_is_rejected() -> None:
    report = make_report("BULLISH", 2000.0)
    setup = report.timeframes["H1"]
    report.timeframes["H1"] = replace(
        setup,
        volatility=replace(setup.volatility, regime=VolatilityRegime.HIGH),
    )
    result = StrategyEngine().evaluate(report, _context(report))

    assert result.rejected[0].reasons == ("volatility_too_high",)


def test_missing_stop_location_is_rejected() -> None:
    report = make_report("BULLISH", 2000.0)
    setup = report.timeframes["H1"]
    report.timeframes["H1"] = replace(
        setup,
        trend=TrendSnapshot(TrendDirection.BULLISH, (), (), 2, 0),
        fair_value_gaps=(),
        order_blocks=(),
    )
    result = StrategyEngine().evaluate(report, _context(report))

    assert result.rejected[0].reasons == ("no_valid_stop_location",)


def test_choose_stop_skips_candidates_inside_noise_band() -> None:
    candidates = ((1999.8, "fvg@1"), (1998.0, "swing@2"))

    assert StrategyEngine._choose_stop(
        Direction.BULLISH, 2000.0, candidates, 1.0
    ) == (1998.0, "swing@2")
    assert StrategyEngine._choose_stop(
        Direction.BULLISH, 2000.0, ((1999.8, "fvg@1"),), 1.0
    ) == (2000.0, "stop_below_noise")


def test_stop_inside_noise_band_is_rejected() -> None:
    report = make_report("BULLISH", 2000.0)
    config = replace(DEFAULT_STRATEGY_CONFIG, minimum_stop_atr=100.0)

    result = StrategyEngine(config).evaluate(report, _context(report))

    assert result.proposals == ()
    assert any("stop_too_close_to_entry" in item.reasons for item in result.rejected)


def test_low_score_setup_is_rejected_with_missing_checks() -> None:
    report = make_report("BULLISH", 2000.0)
    setup = report.timeframes["H1"]
    report.timeframes["H1"] = replace(
        setup,
        sweeps=(),
        structure=(),
        displacements=(),
        fair_value_gaps=(),
        order_blocks=(),
    )
    m15 = report.timeframes["M15"]
    report.timeframes["M15"] = replace(
        m15,
        trend=TrendSnapshot(TrendDirection.RANGING, (), (), 0, 0),
        structure=(),
    )
    report.timeframes["M5"] = replace(report.timeframes["M5"], fair_value_gaps=())
    result = StrategyEngine().evaluate(report, _context(report))

    assert result.proposals == ()
    rejected = result.rejected[0]
    assert rejected.score < 70
    assert "liquidity_sweep" in rejected.reasons
    assert "structure_confirmation" in rejected.reasons
