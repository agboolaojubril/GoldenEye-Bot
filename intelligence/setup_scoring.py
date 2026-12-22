from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ScoreBreakdown:
    score: int
    confirmations: tuple[str, ...]
    missing: tuple[str, ...]


CHECKPOINTS: tuple[tuple[str, int], ...] = (
    ("higher_timeframe_aligned", 20),
    ("liquidity_sweep", 15),
    ("structure_confirmation", 15),
    ("displacement_confirmation", 15),
    ("retracement_area", 10),
    ("lower_timeframe_confirmation", 15),
    ("entry_refinement", 5),
    ("risk_reward", 5),
)


def score_setup(
    *,
    higher_timeframe_aligned: bool,
    liquidity_sweep: bool,
    structure_confirmation: bool,
    displacement_confirmation: bool,
    retracement_area: bool,
    lower_timeframe_confirmation: bool,
    entry_refinement: bool,
    risk_reward_ok: bool,
) -> ScoreBreakdown:
    checks = {
        "higher_timeframe_aligned": higher_timeframe_aligned,
        "liquidity_sweep": liquidity_sweep,
        "structure_confirmation": structure_confirmation,
        "displacement_confirmation": displacement_confirmation,
        "retracement_area": retracement_area,
        "lower_timeframe_confirmation": lower_timeframe_confirmation,
        "entry_refinement": entry_refinement,
        "risk_reward": risk_reward_ok,
    }
    confirmations = tuple(name for name, _ in CHECKPOINTS if checks[name])
    missing = tuple(name for name, _ in CHECKPOINTS if not checks[name])
    score = sum(weight for name, weight in CHECKPOINTS if checks[name])
    return ScoreBreakdown(score=score, confirmations=confirmations, missing=missing)
