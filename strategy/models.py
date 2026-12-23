from __future__ import annotations

from dataclasses import dataclass

from intelligence.models import Direction, TrendDirection


@dataclass(frozen=True)
class SetupProposal:
    symbol: str
    direction: Direction
    score: int
    confirmations: tuple[str, ...]
    higher_timeframe_bias: TrendDirection
    setup_timeframe: str
    entry_timeframe: str
    entry: float
    stop_loss: float
    take_profit: float
    risk_reward: float
    stop_basis: str
    target_basis: str
    setup_time: int
    market_structure: str
    liquidity_conditions: str
    fvg_info: str
    session: str
    spread_points: int
    volatility_regime: str
    icc_phase: str = "none"
    amd_phase: str = "none"
    entry_model: str = "none"


@dataclass(frozen=True)
class RejectedSetup:
    symbol: str
    direction: Direction
    score: int
    reasons: tuple[str, ...]
    created_at: int


@dataclass(frozen=True)
class StrategyResult:
    symbol: str
    proposals: tuple[SetupProposal, ...]
    rejected: tuple[RejectedSetup, ...]
