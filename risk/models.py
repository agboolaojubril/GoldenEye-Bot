from __future__ import annotations

from dataclasses import dataclass

from strategy.models import SetupProposal


@dataclass(frozen=True)
class RiskContext:
    balance: float
    equity: float
    open_positions: int = 0
    trades_today: int = 0
    realized_pnl_today: float = 0.0
    realized_pnl_week: float = 0.0
    consecutive_losses: int = 0
    spread_points: int = 0
    emergency_stop: bool = False
    news_block_reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class ApprovedTrade:
    proposal: SetupProposal
    lot_size: float
    risk_amount: float
    stop_distance: float


@dataclass(frozen=True)
class RejectedTrade:
    proposal: SetupProposal
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class RiskResult:
    approved: tuple[ApprovedTrade, ...]
    rejected: tuple[RejectedTrade, ...]
