from __future__ import annotations

from dataclasses import dataclass

TIMEFRAMES = ("D1", "H4", "H1", "M15", "M5")


@dataclass(frozen=True)
class StrategyConfig:
    higher_timeframes: tuple[str, ...] = ("D1", "H4")
    setup_timeframe: str = "H1"
    entry_timeframes: tuple[str, ...] = ("M15", "M5")
    minimum_setup_score: int = 70
    minimum_confirmations: int = 3
    require_closed_candles: bool = True
    minimum_risk_reward: float = 2.0
    maximum_entry_extension_atr: float = 1.0
    minimum_stop_atr: float = 0.5
    maximum_spread_points: int = 50
    allowed_sessions: tuple[str, ...] = ("LONDON", "NEW_YORK")
    reject_high_volatility: bool = True
    allow_long: bool = True
    allow_short: bool = True
    structure_lookback: int = 12


DEFAULT_STRATEGY_CONFIG = StrategyConfig()
