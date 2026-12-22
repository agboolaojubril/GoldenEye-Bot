from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Iterable, Sequence

from backtesting.models import (
    BacktestMetrics,
    BacktestResult,
    BacktestTrade,
    DatasetPlan,
    PerformanceReport,
)


def metrics_from_profits(
    profits: Sequence[float],
    *,
    initial_equity: float = 0.0,
) -> BacktestMetrics:
    wins = tuple(value for value in profits if value > 0)
    losses = tuple(value for value in profits if value < 0)
    gross_profit = sum(wins)
    gross_loss = -sum(losses)
    equity = initial_equity
    peak = equity
    drawdown = 0.0
    streak_losses = 0
    max_streak_losses = 0
    streak_wins = 0
    max_streak_wins = 0
    for value in profits:
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
        if value < 0:
            streak_losses += 1
            streak_wins = 0
            max_streak_losses = max(max_streak_losses, streak_losses)
        elif value > 0:
            streak_wins += 1
            streak_losses = 0
            max_streak_wins = max(max_streak_wins, streak_wins)
    average_win = gross_profit / len(wins) if wins else 0.0
    average_loss = sum(losses) / len(losses) if losses else 0.0
    return BacktestMetrics(
        trades=len(profits),
        wins=len(wins),
        losses=len(losses),
        breakeven=len(profits) - len(wins) - len(losses),
        net_profit=sum(profits),
        win_rate=len(wins) / len(profits) if profits else 0.0,
        profit_factor=(gross_profit / gross_loss) if gross_loss else None,
        maximum_drawdown=drawdown,
        expectancy=sum(profits) / len(profits) if profits else 0.0,
        average_win=average_win,
        average_loss=average_loss,
        average_reward_to_risk=abs(average_win / average_loss) if average_loss else 0.0,
        max_consecutive_losses=max_streak_losses,
        max_consecutive_wins=max_streak_wins,
        largest_win=max(wins, default=0.0),
        largest_loss=min(losses, default=0.0),
    )


def metrics_from_trades(
    trades: Sequence[BacktestTrade],
    *,
    initial_equity: float = 0.0,
) -> BacktestMetrics:
    base = metrics_from_profits(
        tuple(trade.profit for trade in trades),
        initial_equity=initial_equity,
    )
    totals = (
        sum(trade.commission for trade in trades),
        sum(trade.slippage_cost for trade in trades),
        sum(trade.swap_cost for trade in trades),
        sum(trade.spread_cost for trade in trades),
    )
    realized_rr = [trade.realized_risk_reward for trade in trades if trade.realized_risk_reward > 0]
    if realized_rr:
        base = type(base)(
            **{
                **base.__dict__,
                "average_reward_to_risk": sum(realized_rr) / len(realized_rr),
            }
        )
    return type(base)(
        **{
            **base.__dict__,
            "total_commission": totals[0],
            "total_slippage": totals[1],
            "total_swap": totals[2],
            "total_spread": totals[3],
            "total_transaction_costs": sum(totals),
        }
    )


def _group_metrics(
    trades: Iterable[BacktestTrade],
    key_function,
) -> list[tuple[str, BacktestMetrics]]:
    groups: dict[str, list[BacktestTrade]] = defaultdict(list)
    for trade in trades:
        groups[str(key_function(trade))].append(trade)
    return [
        (key, metrics_from_trades(tuple(group)))
        for key, group in sorted(groups.items())
    ]


def build_performance_report(
    trades: tuple[BacktestTrade, ...],
    plan: DatasetPlan | None = None,
    *,
    initial_balance: float = 0.0,
) -> PerformanceReport:
    by_split: dict[str, BacktestMetrics] = {}
    if plan is not None:
        for window in plan.windows:
            by_split[window.name] = metrics_from_trades(
                tuple(trade for trade in trades if trade.split == window.name)
            )
    else:
        by_split["all"] = metrics_from_trades(trades, initial_equity=initial_balance)
    return PerformanceReport(
        overall=metrics_from_trades(trades, initial_equity=initial_balance),
        by_split=by_split,
        by_month=tuple(
            _group_metrics(
                trades,
                lambda trade: datetime.fromtimestamp(trade.exit_time, tz=timezone.utc).strftime("%Y-%m"),
            )
        ),
        by_day=tuple(
            _group_metrics(
                trades,
                lambda trade: datetime.fromtimestamp(trade.exit_time, tz=timezone.utc).strftime("%Y-%m-%d"),
            )
        ),
        by_market_condition=dict(
            _group_metrics(trades, lambda trade: trade.market_condition)
        ),
        by_session=dict(_group_metrics(trades, lambda trade: trade.session)),
    )


def walk_forward_summary(
    fold_metrics: Sequence[BacktestMetrics],
    maximum_drawdown: float,
) -> tuple[int, int, bool, BacktestMetrics]:
    positive = sum(metrics.expectancy > 0 for metrics in fold_metrics)
    controlled = sum(
        metrics.maximum_drawdown <= maximum_drawdown
        for metrics in fold_metrics
    )
    aggregate = metrics_from_profits(
        tuple(metrics.expectancy for metrics in fold_metrics)
    )
    total = len(fold_metrics)
    consistency = total > 0 and positive >= max(1, (total + 1) // 2) and controlled == total
    return positive, controlled, consistency, aggregate
