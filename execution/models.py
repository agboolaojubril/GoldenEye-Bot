from __future__ import annotations

from dataclasses import dataclass

from intelligence.models import Direction
from risk.models import ApprovedTrade


@dataclass(frozen=True)
class OrderRequest:
    symbol: str
    direction: Direction
    lot_size: float
    entry: float
    stop_loss: float
    take_profit: float
    deviation_points: int = 20
    comment: str = "GOLDEN_EYE"
    client_order_id: str = ""


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    errors: tuple[str, ...]
    normalized_entry: float | None = None
    normalized_stop_loss: float | None = None
    normalized_take_profit: float | None = None
    normalized_volume: float | None = None


@dataclass(frozen=True)
class ExecutionDecision:
    request: OrderRequest
    validation: ValidationResult
    dry_run: bool
    sent: bool
    order_ticket: int | None
    retcode: int | None
    comment: str
    reasons: tuple[str, ...] = ()
    deal_ticket: int | None = None
    filled_price: float | None = None
    slippage_points: float | None = None


@dataclass(frozen=True)
class PositionState:
    ticket: int
    symbol: str
    direction: Direction
    volume: float
    price_open: float
    stop_loss: float
    take_profit: float
    profit: float

    @property
    def has_stop_loss(self) -> bool:
        return self.stop_loss > 0

    @property
    def has_take_profit(self) -> bool:
        return self.take_profit > 0


@dataclass(frozen=True)
class ExecutionReport:
    approved: tuple[ApprovedTrade, ...]
    decisions: tuple[ExecutionDecision, ...]
    positions: tuple[PositionState, ...]
