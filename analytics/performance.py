from __future__ import annotations

from dataclasses import dataclass

from storage.trade_journal import TradeJournal


@dataclass(frozen=True)
class PerformanceSummary:
    closed_trades: int
    wins: int
    losses: int
    breakeven: int
    net_profit: float
    win_rate: float
    profit_factor: float | None
    maximum_drawdown: float


def summarize_performance(journal: TradeJournal) -> PerformanceSummary:
    profits = journal.closed_trade_profits()
    wins = sum(profit > 0 for profit in profits)
    losses = sum(profit < 0 for profit in profits)
    gross_profit = sum(profit for profit in profits if profit > 0)
    gross_loss = -sum(profit for profit in profits if profit < 0)
    equity_curve = 0.0
    peak = 0.0
    maximum_drawdown = 0.0
    for profit in profits:
        equity_curve += profit
        peak = max(peak, equity_curve)
        maximum_drawdown = max(maximum_drawdown, peak - equity_curve)

    return PerformanceSummary(
        closed_trades=len(profits),
        wins=wins,
        losses=losses,
        breakeven=len(profits) - wins - losses,
        net_profit=sum(profits),
        win_rate=(wins / len(profits)) if profits else 0.0,
        profit_factor=(gross_profit / gross_loss) if gross_loss > 0 else None,
        maximum_drawdown=maximum_drawdown,
    )
