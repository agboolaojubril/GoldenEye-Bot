from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RiskLimits:
    risk_per_trade: float = 0.0025
    max_daily_loss: float = 0.005
    max_weekly_loss: float = 0.015
    max_trades_per_day: int = 2
    max_positions: int = 1
    max_consecutive_losses: int = 2
    mandatory_stop_loss: bool = True
    martingale_permitted: bool = False
    grid_permitted: bool = False
    averaging_down_permitted: bool = False
    max_spread_points: int = 50
    max_exposure_lots: float | None = None


DEFAULT_RISK_LIMITS = RiskLimits()
