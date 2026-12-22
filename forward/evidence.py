from __future__ import annotations

import json
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass, replace
from datetime import date
from typing import Any, Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from backtesting.bid_ask import bid_ask_series, end_of_data_quote, entry_quote, exit_quote
from backtesting.broker_hours import BrokerHours
from backtesting.metrics import metrics_from_profits
from backtesting.models import BacktestCosts
from config.risk_limits import DEFAULT_RISK_LIMITS, RiskLimits
from config.strategy_config import DEFAULT_STRATEGY_CONFIG, StrategyConfig
from connection.account_manager import SymbolSpec
from connection.market_data import Candle
from storage.database import session_scope
from storage.models import TradeJournalRow

PAPER_TRADE_EVENT = "forward_paper_trade"
PAPER_SKIP_EVENT = "forward_paper_skipped"
MIN_FORWARD_CLOSED_TRADES = 30
MIN_FORWARD_SPAN_DAYS = 14


@dataclass(frozen=True)
class ForwardDecision:
    event_key: str
    decision_time: int
    symbol: str
    direction: str
    score: int
    lot_size: float
    planned_entry: float
    stop_loss: float
    take_profit: float
    risk_amount: float
    status: str
    details: dict[str, Any]


@dataclass(frozen=True)
class ForwardOutcome:
    status: str
    reason: str = ""
    entry_time: int | None = None
    exit_time: int | None = None
    entry: float | None = None
    exit_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    lot_size: float | None = None
    profit: float | None = None
    gross_profit: float = 0.0
    commission: float = 0.0
    swap_cost: float = 0.0
    swap_nights: int = 0
    slippage_cost: float = 0.0
    spread_cost: float = 0.0
    spread_points: int | None = None
    entry_bid: float | None = None
    entry_ask: float | None = None
    exit_bid: float | None = None
    exit_ask: float | None = None
    holding_seconds: int = 0
    risk_amount: float | None = None
    decision_time: int = 0


@dataclass(frozen=True)
class ForwardSummary:
    symbol: str
    recorded_decisions: int
    skipped_decisions: int
    pending: int
    cancelled: int
    closed: int
    net_profit: float
    expectancy: float
    win_rate: float
    profit_factor: float | None
    maximum_drawdown: float
    max_consecutive_losses: int
    total_commission: float
    total_slippage: float
    total_spread: float
    total_swap: float
    span_days: int
    evidence_sufficient: bool
    deployment_ready: bool = False
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "recorded_decisions": self.recorded_decisions,
            "skipped_decisions": self.skipped_decisions,
            "pending": self.pending,
            "cancelled": self.cancelled,
            "closed": self.closed,
            "net_profit": self.net_profit,
            "expectancy": self.expectancy,
            "win_rate": self.win_rate,
            "profit_factor": self.profit_factor,
            "maximum_drawdown": self.maximum_drawdown,
            "max_consecutive_losses": self.max_consecutive_losses,
            "total_commission": self.total_commission,
            "total_slippage": self.total_slippage,
            "total_spread": self.total_spread,
            "total_swap": self.total_swap,
            "span_days": self.span_days,
            "evidence_sufficient": self.evidence_sufficient,
            "deployment_ready": self.deployment_ready,
            "notes": list(self.notes),
        }


def paper_decision_key(
    *,
    symbol: str,
    decision_time: int,
    direction: str,
    score: int,
    stop_loss: float,
    take_profit: float,
) -> str:
    return (
        f"forward:{symbol}:{decision_time}:{direction}:{score}:"
        f"{stop_loss:.2f}:{take_profit:.2f}"
    )


def skip_decision_key(*, symbol: str, decision_time: int) -> str:
    return f"forward-skip:{symbol}:{decision_time}"


def resolve_paper_trade(
    decision: ForwardDecision,
    m5_candles: tuple[Candle, ...],
    symbol_spec: SymbolSpec,
    *,
    costs: BacktestCosts,
    broker_hours: BrokerHours,
    strategy_config: StrategyConfig = DEFAULT_STRATEGY_CONFIG,
    risk_limits: RiskLimits = DEFAULT_RISK_LIMITS,
    max_holding_hours: int = 48,
) -> ForwardOutcome | None:
    if max_holding_hours < 1:
        raise ValueError("max_holding_hours must be positive")
    series = bid_ask_series(m5_candles, symbol_spec.point, symbol_spec.spread_points)
    times = tuple(bar.time for bar in series)
    entry_index = bisect_left(times, decision.decision_time)
    if entry_index >= len(series):
        return None
    base = ForwardOutcome(
        status="cancelled",
        decision_time=decision.decision_time,
        stop_loss=decision.stop_loss,
        take_profit=decision.take_profit,
        lot_size=decision.lot_size,
    )
    fill_bar = series[entry_index]
    if not broker_hours.is_open(fill_bar.time):
        return replace(base, reason="broker_market_closed")

    spread_points = max(0, fill_bar.spread_points)
    if spread_points > risk_limits.max_spread_points:
        return replace(base, reason="spread_too_wide", spread_points=spread_points)

    fill, entry_bid, entry_ask = entry_quote(
        decision.direction, fill_bar, costs.slippage_points, symbol_spec.point
    )
    levels = _reprice_levels(decision, fill, strategy_config.minimum_risk_reward)
    if levels is None:
        return replace(base, reason="repriced_below_minimum_rr", spread_points=spread_points)
    stop_loss, take_profit = levels
    stop_distance = abs(fill - stop_loss)
    if stop_distance < symbol_spec.stops_level_points * symbol_spec.point:
        return replace(
            base, reason="stop_below_broker_stops_level", spread_points=spread_points
        )

    entry_time = fill_bar.time
    horizon = entry_time + max_holding_hours * 3600
    commission = costs.commission_per_lot * decision.lot_size
    slippage_cost = (
        2 * costs.slippage_points * symbol_spec.point
        / symbol_spec.tick_size * symbol_spec.tick_value * decision.lot_size
    )
    spread_cost = (
        fill_bar.spread_price
        / symbol_spec.tick_size * symbol_spec.tick_value * decision.lot_size
    )
    swap_rate = (
        costs.swap_long_per_lot
        if decision.direction == "BULLISH"
        else costs.swap_short_per_lot
    )
    last_open_bar = None
    for bar in series[entry_index:]:
        if bar.time > horizon:
            break
        if not broker_hours.is_open(bar.time):
            break
        last_open_bar = bar
        quote = exit_quote(
            decision.direction,
            bar,
            stop_loss,
            take_profit,
            costs.slippage_points,
            symbol_spec.point,
        )
        if quote is None:
            continue
        exit_price, exit_bid, exit_ask, reason = quote
        return _build_outcome(
            base=base,
            decision=decision,
            entry_time=entry_time,
            exit_time=bar.time,
            entry=fill,
            exit_price=exit_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            entry_bid=entry_bid,
            entry_ask=entry_ask,
            exit_bid=exit_bid,
            exit_ask=exit_ask,
            reason=reason,
            spread_points=spread_points,
            commission=commission,
            slippage_cost=slippage_cost,
            spread_cost=spread_cost,
            swap_rate=swap_rate,
            symbol_spec=symbol_spec,
            costs=costs,
            broker_hours=broker_hours,
        )

    if last_open_bar is None:
        return None
    reason = "time_exit" if last_open_bar.time >= horizon else "end_of_data"
    exit_price, exit_bid, exit_ask = end_of_data_quote(
        decision.direction,
        last_open_bar,
        costs.slippage_points,
        symbol_spec.point,
    )
    return _build_outcome(
        base=base,
        decision=decision,
        entry_time=entry_time,
        exit_time=last_open_bar.time,
        entry=fill,
        exit_price=exit_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        entry_bid=entry_bid,
        entry_ask=entry_ask,
        exit_bid=exit_bid,
        exit_ask=exit_ask,
        reason=reason,
        spread_points=spread_points,
        commission=commission,
        slippage_cost=slippage_cost,
        spread_cost=spread_cost,
        swap_rate=swap_rate,
        symbol_spec=symbol_spec,
        costs=costs,
        broker_hours=broker_hours,
    )


def _reprice_levels(
    decision: ForwardDecision, fill: float, minimum_risk_reward: float
) -> tuple[float, float] | None:
    if decision.direction == "BULLISH":
        risk = fill - decision.stop_loss
        reward = decision.take_profit - fill
    else:
        risk = decision.stop_loss - fill
        reward = fill - decision.take_profit
    if risk <= 0 or reward <= 0 or reward / risk < minimum_risk_reward:
        return None
    return decision.stop_loss, decision.take_profit


def _build_outcome(
    *,
    base: ForwardOutcome,
    decision: ForwardDecision,
    entry_time: int,
    exit_time: int,
    entry: float,
    exit_price: float,
    stop_loss: float,
    take_profit: float,
    entry_bid: float,
    entry_ask: float,
    exit_bid: float,
    exit_ask: float,
    reason: str,
    spread_points: int,
    commission: float,
    slippage_cost: float,
    spread_cost: float,
    swap_rate: float,
    symbol_spec: SymbolSpec,
    costs: BacktestCosts,
    broker_hours: BrokerHours,
) -> ForwardOutcome:
    gross_profit = (
        (exit_price - entry) if decision.direction == "BULLISH" else (entry - exit_price)
    ) / symbol_spec.tick_size * symbol_spec.tick_value * decision.lot_size
    nights = broker_hours.swap_nights(
        entry_time, exit_time, costs.triple_swap_weekday
    )
    swap_cost = nights * swap_rate * decision.lot_size
    return replace(
        base,
        status="closed",
        reason=reason,
        entry_time=entry_time,
        exit_time=exit_time,
        entry=entry,
        exit_price=exit_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        profit=gross_profit - commission - swap_cost,
        gross_profit=gross_profit,
        commission=commission,
        slippage_cost=slippage_cost,
        spread_cost=spread_cost,
        swap_cost=swap_cost,
        swap_nights=nights,
        spread_points=spread_points,
        entry_bid=entry_bid,
        entry_ask=entry_ask,
        exit_bid=exit_bid,
        exit_ask=exit_ask,
        holding_seconds=max(0, exit_time - entry_time),
        risk_amount=abs(entry - stop_loss)
        / symbol_spec.tick_size * symbol_spec.tick_value * decision.lot_size,
    )


class ForwardLedger:
    def __init__(self, factory: sessionmaker[Session], symbol: str) -> None:
        self.factory = factory
        self.symbol = symbol

    def record_decision(self, decision: ForwardDecision) -> bool:
        return self._insert(
            event_key=decision.event_key,
            event_type=PAPER_TRADE_EVENT,
            event_time=decision.decision_time,
            status=decision.status,
            direction=decision.direction,
            score=decision.score,
            volume=decision.lot_size,
            stop_loss=decision.stop_loss,
            take_profit=decision.take_profit,
            risk_amount=decision.risk_amount,
            details=decision.details,
        )

    def record_skip(
        self, *, decision_time: int, reason: str, details: dict[str, Any]
    ) -> bool:
        return self._insert(
            event_key=skip_decision_key(symbol=self.symbol, decision_time=decision_time),
            event_type=PAPER_SKIP_EVENT,
            event_time=decision_time,
            status=reason,
            details=details,
        )

    def _insert(
        self,
        *,
        event_key: str,
        event_type: str,
        event_time: int,
        status: str = "",
        direction: str = "",
        score: int | None = None,
        volume: float | None = None,
        entry: float | None = None,
        stop_loss: float | None = None,
        take_profit: float | None = None,
        risk_amount: float | None = None,
        profit: float | None = None,
        details: dict[str, Any] | None = None,
    ) -> bool:
        with session_scope(self.factory) as session:
            exists = session.scalar(
                select(TradeJournalRow.id).where(TradeJournalRow.event_key == event_key)
            )
            if exists is not None:
                return False
            session.add(
                TradeJournalRow(
                    event_key=event_key,
                    event_type=event_type,
                    event_time=event_time,
                    symbol=self.symbol,
                    direction=direction,
                    status=status,
                    score=score,
                    volume=volume,
                    entry=entry,
                    stop_loss=stop_loss,
                    take_profit=take_profit,
                    risk_amount=risk_amount,
                    profit=profit,
                    details_json=json.dumps(details or {}, sort_keys=True),
                )
            )
        return True

    def decisions(self, *, event_type: str = PAPER_TRADE_EVENT) -> tuple[ForwardDecision, ...]:
        with session_scope(self.factory) as session:
            rows = session.scalars(
                select(TradeJournalRow)
                .where(
                    TradeJournalRow.symbol == self.symbol,
                    TradeJournalRow.event_type == event_type,
                )
                .order_by(TradeJournalRow.event_time, TradeJournalRow.id)
            ).all()
        return tuple(self._to_decision(row) for row in rows)

    def pending(self) -> tuple[ForwardDecision, ...]:
        return tuple(item for item in self.decisions() if item.status == "pending")

    def apply_outcome(self, event_key: str, outcome: ForwardOutcome) -> bool:
        with session_scope(self.factory) as session:
            row = session.scalar(
                select(TradeJournalRow).where(TradeJournalRow.event_key == event_key)
            )
            if row is None or row.status != "pending":
                return False
            details = json.loads(row.details_json)
            if not isinstance(details, dict):
                details = {}
            details["resolution"] = {
                "status": outcome.status,
                "reason": outcome.reason,
                "entry_time": outcome.entry_time,
                "exit_time": outcome.exit_time,
                "entry": outcome.entry,
                "exit_price": outcome.exit_price,
                "entry_bid": outcome.entry_bid,
                "entry_ask": outcome.entry_ask,
                "exit_bid": outcome.exit_bid,
                "exit_ask": outcome.exit_ask,
                "gross_profit": outcome.gross_profit,
                "commission": outcome.commission,
                "slippage_cost": outcome.slippage_cost,
                "spread_cost": outcome.spread_cost,
                "swap_cost": outcome.swap_cost,
                "swap_nights": outcome.swap_nights,
                "spread_points": outcome.spread_points,
                "holding_seconds": outcome.holding_seconds,
                "risk_amount": outcome.risk_amount,
            }
            row.status = outcome.status
            row.entry = outcome.entry
            row.profit = outcome.profit
            row.details_json = json.dumps(details, sort_keys=True)
        return True

    def today_realized_profit(self, day_start: int) -> float:
        with session_scope(self.factory) as session:
            rows = session.scalars(
                select(TradeJournalRow.profit).where(
                    TradeJournalRow.symbol == self.symbol,
                    TradeJournalRow.event_type == PAPER_TRADE_EVENT,
                    TradeJournalRow.status == "closed",
                    TradeJournalRow.event_time >= day_start,
                )
            ).all()
        return sum(float(value) for value in rows if value is not None)

    def today_decision_count(self, day_start: int) -> int:
        with session_scope(self.factory) as session:
            rows = session.scalars(
                select(TradeJournalRow.id).where(
                    TradeJournalRow.symbol == self.symbol,
                    TradeJournalRow.event_type == PAPER_TRADE_EVENT,
                    TradeJournalRow.event_time >= day_start,
                )
            ).all()
        return len(rows)

    def realized_profit_since(self, start_time: int) -> float:
        with session_scope(self.factory) as session:
            rows = session.scalars(
                select(TradeJournalRow.profit).where(
                    TradeJournalRow.symbol == self.symbol,
                    TradeJournalRow.event_type == PAPER_TRADE_EVENT,
                    TradeJournalRow.status == "closed",
                    TradeJournalRow.event_time >= start_time,
                )
            ).all()
        return sum(float(value) for value in rows if value is not None)

    def closed_outcomes(self) -> tuple[tuple[date, float], ...]:
        from datetime import datetime, timezone

        outcomes: list[tuple[date, float]] = []
        for row in self._closed_rows():
            details = json.loads(row.details_json)
            resolution = details.get("resolution", {})
            exit_time = resolution.get("exit_time") or row.event_time
            outcomes.append(
                (
                    datetime.fromtimestamp(int(exit_time), tz=timezone.utc).date(),
                    float(row.profit or 0.0),
                )
            )
        return tuple(reversed(outcomes))

    def summary(
        self,
        *,
        min_closed: int = MIN_FORWARD_CLOSED_TRADES,
        min_span_days: int = MIN_FORWARD_SPAN_DAYS,
    ) -> ForwardSummary:
        all_decisions = self.decisions()
        resolved = self._closed_rows()
        profits = tuple(float(row.profit or 0.0) for row in resolved)
        metrics = metrics_from_profits(profits)
        costs = Counter()
        for row in resolved:
            details = json.loads(row.details_json)
            resolution = details.get("resolution", {})
            for key in ("commission", "slippage_cost", "spread_cost", "swap_cost"):
                costs[key] += float(resolution.get(key, 0.0))
        span_days = (
            (resolved[-1].event_time - resolved[0].event_time) // 86400 + 1
            if len(resolved) >= 2
            else 0
        )
        sufficient = len(resolved) >= min_closed and span_days >= min_span_days
        notes = []
        if not sufficient:
            notes.append(
                f"Insufficient forward demo evidence: {len(resolved)} closed paper trades "
                f"over {span_days} days (need >= {min_closed} trades and >= {min_span_days} days)."
            )
        if metrics.expectancy <= 0:
            notes.append("Forward net expectancy is not positive after realistic costs.")
        notes.append("Forward paper evidence never authorizes autonomous order submission.")
        return ForwardSummary(
            symbol=self.symbol,
            recorded_decisions=len(all_decisions),
            skipped_decisions=self.count_skips(),
            pending=sum(1 for item in all_decisions if item.status == "pending"),
            cancelled=sum(1 for item in all_decisions if item.status == "cancelled"),
            closed=len(resolved),
            net_profit=metrics.net_profit,
            expectancy=metrics.expectancy,
            win_rate=metrics.win_rate,
            profit_factor=metrics.profit_factor,
            maximum_drawdown=metrics.maximum_drawdown,
            max_consecutive_losses=metrics.max_consecutive_losses,
            total_commission=costs["commission"],
            total_slippage=costs["slippage_cost"],
            total_spread=costs["spread_cost"],
            total_swap=costs["swap_cost"],
            span_days=span_days,
            evidence_sufficient=sufficient,
            notes=tuple(notes),
        )

    def count_skips(self) -> int:
        with session_scope(self.factory) as session:
            from sqlalchemy import func

            result = session.scalar(
                select(func.count(TradeJournalRow.id)).where(
                    TradeJournalRow.symbol == self.symbol,
                    TradeJournalRow.event_type == PAPER_SKIP_EVENT,
                )
            )
        return int(result or 0)

    def _closed_rows(self) -> tuple[TradeJournalRow, ...]:
        with session_scope(self.factory) as session:
            return tuple(
                session.scalars(
                    select(TradeJournalRow)
                    .where(
                        TradeJournalRow.symbol == self.symbol,
                        TradeJournalRow.event_type == PAPER_TRADE_EVENT,
                        TradeJournalRow.status == "closed",
                    )
                    .order_by(TradeJournalRow.event_time, TradeJournalRow.id)
                ).all()
            )

    @staticmethod
    def _to_decision(row: TradeJournalRow) -> ForwardDecision:
        details = json.loads(row.details_json)
        if not isinstance(details, dict):
            raise ValueError(f"Invalid forward decision details for {row.event_key}")
        return ForwardDecision(
            event_key=row.event_key,
            decision_time=row.event_time,
            symbol=row.symbol,
            direction=row.direction,
            score=int(row.score or 0),
            lot_size=float(row.volume or 0.0),
            planned_entry=float(details.get("planned_entry", 0.0)),
            stop_loss=float(row.stop_loss or 0.0),
            take_profit=float(row.take_profit or 0.0),
            risk_amount=float(row.risk_amount or 0.0),
            status=row.status,
            details=details,
        )
