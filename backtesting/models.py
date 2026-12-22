from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping


@dataclass(frozen=True)
class BacktestCosts:
    commission_per_lot: float = 7.0
    slippage_points: float = 10.0
    swap_long_per_lot: float = 12.6
    swap_short_per_lot: float = 4.6
    triple_swap_weekday: int = 2

    def __post_init__(self) -> None:
        if min(
            self.commission_per_lot,
            self.slippage_points,
            self.swap_long_per_lot,
            self.swap_short_per_lot,
        ) < 0:
            raise ValueError("backtest costs must not be negative")
        if not 0 <= self.triple_swap_weekday <= 6:
            raise ValueError("triple_swap_weekday must be a weekday in 0..6")


@dataclass(frozen=True)
class BacktestTrade:
    decision_time: int
    entry_time: int
    exit_time: int
    symbol: str
    direction: str
    score: int
    lot_size: float
    entry: float
    exit: float
    stop_loss: float
    take_profit: float
    profit: float
    exit_reason: str
    out_of_sample: bool
    split: str = "development"
    session: str = "LONDON"
    volatility_regime: str = "NORMAL"
    market_condition: str = "RANGING"
    entry_bid: float = 0.0
    entry_ask: float = 0.0
    exit_bid: float = 0.0
    exit_ask: float = 0.0
    commission: float = 0.0
    slippage_cost: float = 0.0
    swap_cost: float = 0.0
    spread_cost: float = 0.0
    gross_profit: float = 0.0
    planned_risk_reward: float = 0.0
    realized_risk_reward: float = 0.0
    holding_seconds: int = 0
    swap_nights: int = 0


@dataclass(frozen=True)
class BacktestMetrics:
    trades: int
    wins: int
    losses: int
    breakeven: int
    net_profit: float
    win_rate: float
    profit_factor: float | None
    maximum_drawdown: float
    expectancy: float = 0.0
    average_win: float = 0.0
    average_loss: float = 0.0
    average_reward_to_risk: float = 0.0
    max_consecutive_losses: int = 0
    max_consecutive_wins: int = 0
    largest_win: float = 0.0
    largest_loss: float = 0.0
    total_commission: float = 0.0
    total_slippage: float = 0.0
    total_swap: float = 0.0
    total_spread: float = 0.0
    total_transaction_costs: float = 0.0


@dataclass(frozen=True)
class SplitWindow:
    name: str
    start: int
    end: int
    bars: int


@dataclass(frozen=True)
class DatasetPlan:
    windows: tuple[SplitWindow, ...]
    embargo_seconds: int
    embargo_gaps: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class WalkForwardFold:
    index: int
    train_start: int
    train_end: int
    test_start: int
    test_end: int
    method: str = "purged_expanding"


@dataclass(frozen=True)
class WalkForwardResult:
    metrics: BacktestMetrics
    test_start: int
    test_end: int


@dataclass(frozen=True)
class WalkForwardReport:
    folds: tuple[WalkForwardResult, ...]
    positive_expectancy_folds: int
    drawdown_controlled_folds: int
    consistency_passed: bool
    aggregate: BacktestMetrics
    maximum_drawdown_fraction: float


@dataclass(frozen=True)
class PerformanceReport:
    overall: BacktestMetrics
    by_split: Mapping[str, BacktestMetrics]
    by_month: tuple[tuple[str, BacktestMetrics], ...]
    by_day: tuple[tuple[str, BacktestMetrics], ...]
    by_market_condition: Mapping[str, BacktestMetrics]
    by_session: Mapping[str, BacktestMetrics]


@dataclass(frozen=True)
class BacktestResult:
    symbol: str
    initial_balance: float
    final_balance: float
    bars_evaluated: int
    proposals: int
    strategy_rejections: int
    risk_rejections: int
    trades: tuple[BacktestTrade, ...]
    in_sample: BacktestMetrics
    out_of_sample: BacktestMetrics
    costs: BacktestCosts = field(default_factory=BacktestCosts)
    risk_rejection_reasons: Mapping[str, int] = field(default_factory=dict)
    strategy_rejection_reasons: Mapping[str, int] = field(default_factory=dict)
    split_plan: DatasetPlan | None = None
    performance: PerformanceReport | None = None
    walk_forward: WalkForwardReport | None = None
    data_quality: Mapping[str, object] = field(default_factory=dict)
