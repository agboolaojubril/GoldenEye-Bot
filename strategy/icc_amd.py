from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from config.strategy_config import StrategyConfig
from intelligence.fair_value_gaps import unmitigated_fvgs
from intelligence.models import Direction, IntelligenceReport, StructureKind, SweepKind, TrendDirection


class ICCPhase(str, Enum):
    INDICATION = "INDICATION"
    CORRECTION = "CORRECTION"
    CONTINUATION = "CONTINUATION"


class AMDPhase(str, Enum):
    ACCUMULATION = "ACCUMULATION"
    MANIPULATION = "MANIPULATION"
    DISTRIBUTION = "DISTRIBUTION"


@dataclass(frozen=True)
class ICCSequence:
    phase: ICCPhase
    amd_phase: AMDPhase
    complete: bool
    direction: Direction
    reasons: tuple[str, ...] = ()
    indication_liquidity: tuple[float, ...] = field(default_factory=tuple)
    sweep_time: int | None = None
    displacement_time: int | None = None
    continuation_time: int | None = None
    entry_model: str = "none"


def _ordered(*times: int | None) -> bool:
    values = [item for item in times if item is not None]
    return all(a <= b for a, b in zip(values, values[1:]))


def evaluate_icc_amd(
    report: IntelligenceReport,
    context_direction: Direction,
    entry: float,
    config: StrategyConfig,
) -> ICCSequence:
    setup = report.timeframes[config.setup_timeframe]
    m15 = report.timeframes[config.entry_timeframes[0]]
    m5 = report.timeframes[config.entry_timeframes[1]]
    missing: list[str] = []

    d1 = report.timeframes[config.higher_timeframes[0]].trend.direction
    h4 = report.timeframes[config.higher_timeframes[1]].trend.direction
    bias = d1 if d1 is h4 or h4 is TrendDirection.RANGING else (h4 if d1 is TrendDirection.RANGING else TrendDirection.RANGING)
    if bias.value != context_direction.value:
        missing.append("indication_higher_timeframe_conflict")

    desired_sweep = SweepKind.SELL_SIDE if context_direction is Direction.BULLISH else SweepKind.BUY_SIDE
    levels = setup.equal_levels + report.higher_timeframe_levels
    if context_direction is Direction.BULLISH:
        indication_liquidity = tuple(dict.fromkeys(level.price for level in levels if level.price > entry))
    else:
        indication_liquidity = tuple(dict.fromkeys(level.price for level in levels if level.price < entry))
    if not indication_liquidity:
        missing.append("indication_liquidity_target_missing")

    sweeps = [sweep for sweep in setup.sweeps if sweep.kind is desired_sweep]
    if not sweeps:
        missing.append("correction_liquidity_sweep_missing")
    displacements = [item for item in setup.displacements if item.direction is context_direction]
    if not displacements:
        missing.append("correction_displacement_missing")

    sweep_time = min((item.time for item in sweeps), default=None)
    displacement_time = min((item.time for item in displacements), default=None)
    if sweep_time is not None and displacement_time is not None and not _ordered(sweep_time, displacement_time):
        missing.append("correction_displacement_before_sweep")

    structures = [
        event
        for event in setup.structure
        if event.direction is context_direction and event.kind in {StructureKind.BOS, StructureKind.CHOCH}
    ]
    if not structures:
        missing.append("continuation_structure_shift_missing")
    continuation_time = min((event.time for event in structures), default=None)
    if displacement_time is not None and continuation_time is not None and not _ordered(displacement_time, continuation_time):
        missing.append("continuation_before_correction")

    fvgs = [gap for gap in unmitigated_fvgs(setup.fair_value_gaps) if gap.direction is context_direction]
    order_blocks = [
        block for block in setup.order_blocks if block.direction is context_direction and not block.mitigated
    ]
    if not (fvgs or order_blocks):
        missing.append("continuation_retracement_zone_missing")

    m15_aligned = m15.trend.direction.value == context_direction.value
    m15_structure = any(event.direction is context_direction for event in m15.structure)
    m5_fvg = any(gap.direction is context_direction for gap in unmitigated_fvgs(m5.fair_value_gaps))
    if not (m15_aligned and m15_structure):
        missing.append("amd_entry_m15_confirmation_missing")

    if not missing and m5_fvg:
        entry_model = "M15_AMD_FVG_REFINEMENT"
    elif not missing:
        entry_model = "M15_AMD_STRUCTURE"
    else:
        entry_model = "none"

    amd_phase = AMDPhase.MANIPULATION if not sweeps else (
        AMDPhase.DISTRIBUTION if displacements and structures else AMDPhase.ACCUMULATION
    )
    phase = (
        ICCPhase.CONTINUATION if not missing
        else ICCPhase.CORRECTION if not any(item.startswith("correction_") for item in missing) and indication_liquidity
        else ICCPhase.INDICATION
    )
    return ICCSequence(
        phase=phase,
        amd_phase=amd_phase,
        complete=not missing,
        direction=context_direction,
        reasons=tuple(dict.fromkeys(missing)),
        indication_liquidity=indication_liquidity,
        sweep_time=sweep_time,
        displacement_time=displacement_time,
        continuation_time=continuation_time,
        entry_model=entry_model,
    )
