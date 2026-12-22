from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, timezone
from typing import Mapping

from backtesting.bid_ask import (
    bid_ask_series,
    end_of_data_quote,
    entry_quote,
    exit_quote,
)
from backtesting.broker_hours import BrokerHours
from backtesting.metrics import (
    build_performance_report,
    metrics_from_profits,
    metrics_from_trades,
)
from backtesting.models import (
    BacktestCosts,
    BacktestMetrics,
    BacktestResult,
    BacktestTrade,
    DatasetPlan,
    SplitWindow,
)
from backtesting.splits import build_dataset_plan, in_embargo, split_for_time
from config.risk_limits import DEFAULT_RISK_LIMITS, RiskLimits
from config.strategy_config import DEFAULT_STRATEGY_CONFIG, TIMEFRAMES, StrategyConfig
from connection.account_manager import SymbolSpec
from connection.market_data import Candle
from connection.trading_sessions import TIMEFRAME_SECONDS
from intelligence.analyser import IntelligenceAnalyser
from intelligence.models import IntelligenceReport
from intelligence.session_behaviour import session_for_time
from risk.models import RiskContext
from risk.risk_engine import RiskEngine
from risk.streaks import daily_consecutive_losses
from strategy.models import SetupProposal
from strategy.strategy_engine import StrategyContext, StrategyEngine

_WARMUP_CANDLES = 50


class BacktestError(ValueError):
    pass


class _HistoricalDataView:
    def __init__(
        self,
        symbol: str,
        candles: Mapping[str, tuple[Candle, ...]],
        decision_time: int,
        history_limit: int,
        candle_times: Mapping[str, tuple[int, ...]] | None = None,
    ) -> None:
        self.symbol = symbol
        self.candles = candles
        self.candle_times = candle_times or {
            timeframe: tuple(candle.time for candle in series)
            for timeframe, series in candles.items()
        }
        self.decision_time = decision_time
        self.history_limit = history_limit

    def require_reliable(self, symbol: str, timeframe: str) -> None:
        if symbol != self.symbol or timeframe not in self.candles:
            raise BacktestError(f"Missing historical data for {symbol} {timeframe}")

    def stored_candles(
        self, symbol: str, timeframe: str, limit: int = 500
    ) -> tuple[Candle, ...]:
        if symbol != self.symbol:
            raise BacktestError(f"Historical view is for {self.symbol}, not {symbol}")
        seconds = TIMEFRAME_SECONDS[timeframe]
        series = self.candles[timeframe]
        cutoff = self.decision_time - seconds
        end = bisect_right(self.candle_times[timeframe], cutoff)
        start = max(0, end - min(limit, self.history_limit))
        closed = series[start:end]
        if not closed:
            return ()

        last = closed[-1]
        sentinel_time = max(self.decision_time, last.time + 1)
        sentinel = Candle(
            time=sentinel_time,
            open=last.close,
            high=last.close,
            low=last.close,
            close=last.close,
            tick_volume=0,
            spread_points=last.spread_points,
            real_volume=0,
        )
        return closed + (sentinel,)


class BacktestEngine:
    def __init__(
        self,
        *,
        strategy_config: StrategyConfig = DEFAULT_STRATEGY_CONFIG,
        risk_limits: RiskLimits = DEFAULT_RISK_LIMITS,
        initial_balance: float = 10_000.0,
        history_limit: int = 250,
        warmup_candles: int = _WARMUP_CANDLES,
        out_of_sample_fraction: float = 0.3,
        costs: BacktestCosts | None = None,
        broker_hours: BrokerHours | None = None,
        embargo_hours: int = 48,
        analysis_cache: dict[int, IntelligenceReport] | None = None,
    ) -> None:
        if initial_balance <= 0:
            raise ValueError("initial_balance must be positive")
        if history_limit < warmup_candles or warmup_candles < 10:
            raise ValueError("history_limit must be at least warmup_candles >= 10")
        if not 0 < out_of_sample_fraction < 1:
            raise ValueError("out_of_sample_fraction must be between zero and one")
        if embargo_hours < 0:
            raise ValueError("embargo_hours must not be negative")
        self.strategy_config = strategy_config
        self.risk_limits = risk_limits
        self.initial_balance = initial_balance
        self.history_limit = history_limit
        self.warmup_candles = warmup_candles
        self.out_of_sample_fraction = out_of_sample_fraction
        self.costs = costs
        self.broker_hours = broker_hours or BrokerHours()
        self.embargo_hours = embargo_hours
        self.analysis_cache = analysis_cache

    def run(
        self,
        symbol: str,
        candles: Mapping[str, tuple[Candle, ...]],
        symbol_spec: SymbolSpec,
        *,
        max_bars: int | None = 100,
        start_time: int | None = None,
        end_time: int | None = None,
        split_plan: DatasetPlan | None = None,
    ) -> BacktestResult:
        self._validate_inputs(symbol, candles, symbol_spec, max_bars)
        costs = self.costs or BacktestCosts(
            swap_long_per_lot=symbol_spec.swap_long_cost_per_lot or 12.6,
            swap_short_per_lot=symbol_spec.swap_short_cost_per_lot or 4.6,
        )
        decision_bars = candles[self.strategy_config.setup_timeframe]
        m5_candles = candles["M5"]
        candle_times = {
            timeframe: tuple(candle.time for candle in series)
            for timeframe, series in candles.items()
        }
        m5_times = candle_times["M5"]
        first_m5_time = m5_times[0]
        last_m5_time = m5_times[-1]
        setup_seconds = TIMEFRAME_SECONDS[self.strategy_config.setup_timeframe]
        eligible = tuple(
            bar
            for bar in decision_bars[self.warmup_candles - 1 :]
            if first_m5_time <= bar.time + setup_seconds < last_m5_time
            and (start_time is None or bar.time + setup_seconds >= start_time)
            and (end_time is None or bar.time + setup_seconds <= end_time)
        )
        if max_bars is not None:
            eligible = eligible[-max_bars:]
        if not eligible:
            raise BacktestError("No H1 decision bars overlap the available M5 execution history")

        decision_close_times = tuple(bar.time + setup_seconds for bar in eligible)
        plan = split_plan or (
            build_dataset_plan(decision_close_times, embargo_hours=self.embargo_hours)
            if len(decision_close_times) >= 3
            else DatasetPlan(
                windows=(
                    SplitWindow(
                        "development",
                        decision_close_times[0],
                        decision_close_times[-1],
                        len(decision_close_times),
                    ),
                ),
                embargo_seconds=0,
                embargo_gaps=(),
            )
        )
        split_time = eligible[
            min(
                len(eligible) - 1,
                max(1, int(len(eligible) * (1 - self.out_of_sample_fraction))),
            )
        ].time
        missing_m5 = self.broker_hours.missing_bars(m5_candles, "M5")
        if missing_m5:
            raise BacktestError(
                f"M5 history has {len(missing_m5)} missing bars within broker trading hours"
            )
        m5_bid_ask = bid_ask_series(m5_candles, symbol_spec.point, symbol_spec.spread_points)

        strategy_engine = StrategyEngine(self.strategy_config)
        risk_engine = RiskEngine(self.risk_limits)
        trades: list[BacktestTrade] = []
        strategy_rejections = 0
        risk_rejections = 0
        strategy_rejection_reasons: Counter[tuple[str, ...]] = Counter()
        risk_rejection_reasons: Counter[tuple[str, ...]] = Counter()
        proposals_count = 0
        balance = self.initial_balance
        completed_today: dict[date, float] = {}
        completed_week: dict[date, float] = {}
        trade_count_by_day: dict[date, int] = {}
        closed_outcomes: list[tuple[date, float]] = []
        bars_evaluated = 0
        bar_index = 0

        while bar_index < len(eligible):
            decision_bar = eligible[bar_index]
            decision_time = decision_bar.time + setup_seconds
            if in_embargo(plan, decision_time) or not self.broker_hours.is_open(decision_time):
                bar_index += 1
                continue
            view = _HistoricalDataView(
                symbol,
                candles,
                decision_time,
                self.history_limit,
                candle_times,
            )
            if self.analysis_cache is not None and decision_time in self.analysis_cache:
                report = self.analysis_cache[decision_time]
            else:
                report = IntelligenceAnalyser(view, symbol).analyse()
                if self.analysis_cache is not None:
                    self.analysis_cache[decision_time] = report
            setup = report.timeframes[self.strategy_config.setup_timeframe]
            market_condition = f"{setup.trend.direction.value}_{setup.volatility.regime.value}"

            latest_m5 = _closed_candle(m5_candles, decision_time, "M5", m5_times)
            spread = max(
                latest_m5.spread_points if latest_m5 else decision_bar.spread_points,
                symbol_spec.spread_points,
            )
            result = strategy_engine.evaluate(
                report,
                StrategyContext(
                    price=decision_bar.close,
                    spread_points=spread,
                    server_time=decision_time,
                    session=session_for_time(decision_time),
                ),
            )
            bars_evaluated += 1
            strategy_rejections += len(result.rejected)
            strategy_rejection_reasons.update(rejected.reasons for rejected in result.rejected)
            if not result.proposals:
                bar_index += 1
                continue
            proposals_count += len(result.proposals)
            proposal = result.proposals[0]
            fill_index = _next_candle_index(m5_candles, decision_time, m5_times)
            if fill_index is None:
                break
            fill_bar = m5_bid_ask[fill_index]
            if not self.broker_hours.is_open(fill_bar.time):
                risk_rejections += 1
                risk_rejection_reasons[("broker_market_closed",)] += 1
                bar_index += 1
                continue

            spread_points = max(0, fill_bar.spread_points)
            if spread_points > self.risk_limits.max_spread_points:
                risk_rejections += 1
                risk_rejection_reasons[("spread_too_wide",)] += 1
                bar_index += 1
                continue

            fill, entry_bid, entry_ask = entry_quote(
                proposal.direction.value,
                fill_bar,
                costs.slippage_points,
                symbol_spec.point,
            )
            repriced_proposal = _reprice_for_fill(
                proposal,
                fill,
                spread_points,
                self.strategy_config.minimum_risk_reward,
            )
            if repriced_proposal is None:
                risk_rejections += 1
                risk_rejection_reasons[("repriced_below_minimum_rr",)] += 1
                bar_index += 1
                continue
            proposal = repriced_proposal
            stop_distance = abs(fill - proposal.stop_loss)
            if stop_distance < symbol_spec.stops_level_points * symbol_spec.point:
                risk_rejections += 1
                risk_rejection_reasons[("stop_below_broker_stops_level",)] += 1
                bar_index += 1
                continue

            day = datetime.fromtimestamp(decision_time, tz=timezone.utc).date()
            week_start = day.fromordinal(day.toordinal() - day.isoweekday() + 1)
            account_context = RiskContext(
                balance=balance,
                equity=balance,
                trades_today=trade_count_by_day.get(day, 0),
                realized_pnl_today=completed_today.get(day, 0.0),
                realized_pnl_week=completed_week.get(week_start, 0.0),
                consecutive_losses=daily_consecutive_losses(closed_outcomes, day),
                spread_points=spread_points,
            )
            risk = risk_engine.evaluate(proposal, account_context, symbol_spec)
            if not risk.approved:
                risk_rejections += len(risk.rejected)
                risk_rejection_reasons.update(rejected.reasons for rejected in risk.rejected)
                bar_index += 1
                continue

            approved = risk.approved[0]
            exit_data = simulate_bid_ask_exit(
                m5_bid_ask,
                fill_index,
                proposal.direction.value,
                fill,
                proposal.stop_loss,
                proposal.take_profit,
                approved.lot_size,
                symbol_spec,
                costs=costs,
                broker_hours=self.broker_hours,
            )
            if exit_data is None:
                break
            (
                exit_time,
                exit_price,
                profit,
                exit_reason,
                exit_bid,
                exit_ask,
                commission,
                swap_cost,
                swap_nights,
                slippage_cost,
                spread_cost,
                gross_profit,
            ) = exit_data
            split = split_for_time(plan, decision_time)
            out_of_sample = (
                split == "out_of_sample" if len(plan.windows) > 1 else decision_time >= split_time
            )
            trades.append(
                BacktestTrade(
                    decision_time=decision_time,
                    entry_time=fill_bar.time,
                    exit_time=exit_time,
                    symbol=symbol,
                    direction=proposal.direction.value,
                    score=proposal.score,
                    lot_size=approved.lot_size,
                    entry=fill,
                    exit=exit_price,
                    stop_loss=proposal.stop_loss,
                    take_profit=proposal.take_profit,
                    profit=profit,
                    exit_reason=exit_reason,
                    out_of_sample=out_of_sample,
                    split=split or "embargo",
                    session=proposal.session,
                    volatility_regime=setup.volatility.regime.value,
                    market_condition=market_condition,
                    entry_bid=entry_bid,
                    entry_ask=entry_ask,
                    exit_bid=exit_bid,
                    exit_ask=exit_ask,
                    commission=commission,
                    slippage_cost=slippage_cost,
                    swap_cost=swap_cost,
                    spread_cost=spread_cost,
                    gross_profit=gross_profit,
                    planned_risk_reward=proposal.risk_reward,
                    realized_risk_reward=(
                        abs(exit_price - fill) / stop_distance if stop_distance > 0 else 0.0
                    ),
                    holding_seconds=max(0, exit_time - fill_bar.time),
                    swap_nights=swap_nights,
                )
            )
            balance += profit
            exit_day = datetime.fromtimestamp(exit_time, tz=timezone.utc).date()
            exit_week_start = exit_day.fromordinal(
                exit_day.toordinal() - exit_day.isoweekday() + 1
            )
            completed_today[exit_day] = completed_today.get(exit_day, 0.0) + profit
            completed_week[exit_week_start] = (
                completed_week.get(exit_week_start, 0.0) + profit
            )
            trade_count_by_day[day] = trade_count_by_day.get(day, 0) + 1
            closed_outcomes.insert(0, (exit_day, profit))

            next_decision = bisect_right(decision_close_times, exit_time)
            bar_index = max(bar_index + 1, next_decision)

        trades_tuple = tuple(trades)
        return BacktestResult(
            symbol=symbol,
            initial_balance=self.initial_balance,
            final_balance=balance,
            bars_evaluated=bars_evaluated,
            proposals=proposals_count,
            strategy_rejections=strategy_rejections,
            risk_rejections=risk_rejections,
            trades=trades_tuple,
            in_sample=metrics_from_trades(
                tuple(item for item in trades_tuple if not item.out_of_sample),
                initial_equity=self.initial_balance,
            ),
            out_of_sample=metrics_from_trades(
                tuple(item for item in trades_tuple if item.out_of_sample)
            ),
            costs=costs,
            risk_rejection_reasons={
                ", ".join(reasons): count
                for reasons, count in risk_rejection_reasons.most_common()
            },
            strategy_rejection_reasons={
                ", ".join(reasons): count
                for reasons, count in strategy_rejection_reasons.most_common()
            },
            split_plan=plan,
            performance=build_performance_report(
                trades_tuple, plan, initial_balance=self.initial_balance
            ),
            data_quality={
                "m5_bars": len(m5_candles),
                "m5_missing_bars": len(missing_m5),
                "decision_bars": len(eligible),
                "embargo_gaps": len(plan.embargo_gaps),
                "embargo_hours": self.embargo_hours,
                "splits": {window.name: window.bars for window in plan.windows},
                "swap_long_per_lot": costs.swap_long_per_lot,
                "swap_short_per_lot": costs.swap_short_per_lot,
            },
        )

    def _validate_inputs(
        self,
        symbol: str,
        candles: Mapping[str, tuple[Candle, ...]],
        symbol_spec: SymbolSpec,
        max_bars: int | None,
    ) -> None:
        if max_bars is not None and max_bars < 1:
            raise ValueError("max_bars must be positive")
        if symbol_spec.symbol != symbol:
            raise BacktestError(
                f"Symbol specification {symbol_spec.symbol} does not match {symbol}"
            )
        missing = [timeframe for timeframe in TIMEFRAMES if timeframe not in candles]
        if missing:
            raise BacktestError(f"Missing timeframe data: {', '.join(missing)}")
        for timeframe in TIMEFRAMES:
            series = candles[timeframe]
            if len(series) < self.warmup_candles:
                raise BacktestError(
                    f"Insufficient {timeframe} history: {len(series)} "
                    f"(need {self.warmup_candles})"
                )
            if any(
                following.time <= previous.time
                for previous, following in zip(series, series[1:])
            ):
                raise BacktestError(f"{timeframe} candles must be strictly chronological")


def simulate_bid_ask_exit(
    series: tuple,
    entry_index: int,
    direction: str,
    entry: float,
    stop_loss: float,
    take_profit: float,
    lot_size: float,
    symbol_spec: SymbolSpec,
    *,
    costs: BacktestCosts,
    broker_hours: BrokerHours,
) -> tuple[float, float, float, str, float, float, float, float, int, float, float, float] | None:
    if symbol_spec.tick_size <= 0 or symbol_spec.tick_value <= 0:
        raise BacktestError("Symbol tick size and value must be positive")
    if not series:
        return None
    commission = costs.commission_per_lot * lot_size
    slippage_cost = (
        2 * costs.slippage_points * symbol_spec.point
        / symbol_spec.tick_size * symbol_spec.tick_value * lot_size
    )
    spread_cost = (
        series[entry_index].spread_price
        / symbol_spec.tick_size * symbol_spec.tick_value * lot_size
    )
    entry_time = series[entry_index].time
    swap_rate = (
        costs.swap_long_per_lot if direction == "BULLISH" else costs.swap_short_per_lot
    )
    last_open_bar = None
    for bar in series[entry_index:]:
        if not broker_hours.is_open(bar.time):
            break
        last_open_bar = bar
        quote = exit_quote(
            direction, bar, stop_loss, take_profit, costs.slippage_points, symbol_spec.point
        )
        if quote is None:
            continue
        exit_price, exit_bid, exit_ask, reason = quote
        gross_profit = (
            (exit_price - entry) if direction == "BULLISH" else (entry - exit_price)
        ) / symbol_spec.tick_size * symbol_spec.tick_value * lot_size
        nights = broker_hours.swap_nights(
            entry_time, bar.time, costs.triple_swap_weekday
        )
        swap_cost = nights * swap_rate * lot_size
        return (
            bar.time,
            exit_price,
            gross_profit - commission - swap_cost,
            reason,
            exit_bid,
            exit_ask,
            commission,
            swap_cost,
            nights,
            slippage_cost,
            spread_cost,
            gross_profit,
        )

    bar = last_open_bar or series[entry_index]
    exit_price, exit_bid, exit_ask = end_of_data_quote(
        direction, bar, costs.slippage_points, symbol_spec.point
    )
    gross_profit = (
        (exit_price - entry) if direction == "BULLISH" else (entry - exit_price)
    ) / symbol_spec.tick_size * symbol_spec.tick_value * lot_size
    nights = broker_hours.swap_nights(entry_time, bar.time, costs.triple_swap_weekday)
    swap_cost = nights * swap_rate * lot_size
    return (
        bar.time,
        exit_price,
        gross_profit - commission - swap_cost,
        "end_of_data" if last_open_bar is not None else "broker_close",
        exit_bid,
        exit_ask,
        commission,
        swap_cost,
        nights,
        slippage_cost,
        spread_cost,
        gross_profit,
    )


def simulate_exit(
    candles: tuple[Candle, ...],
    entry_index: int,
    direction: str,
    entry: float,
    stop_loss: float,
    take_profit: float,
    lot_size: float,
    symbol_spec: SymbolSpec,
    *,
    costs: BacktestCosts | None = None,
) -> tuple[int, float, float, str] | None:
    result = simulate_bid_ask_exit(
        bid_ask_series(candles, symbol_spec.point),
        entry_index,
        direction,
        entry,
        stop_loss,
        take_profit,
        lot_size,
        symbol_spec,
        costs=costs or BacktestCosts(0.0, 0.0, 0.0, 0.0),
        broker_hours=BrokerHours(
            holidays=frozenset(), break_hours=frozenset(), early_close_dates=frozenset()
        ),
    )
    return None if result is None else (result[0], result[1], result[2], result[3])


def _closed_candle(
    candles: tuple[Candle, ...],
    decision_time: int,
    timeframe: str,
    candle_times: tuple[int, ...] | None = None,
) -> Candle | None:
    if not candles:
        return None
    times = candle_times or tuple(candle.time for candle in candles)
    index = bisect_right(times, decision_time - TIMEFRAME_SECONDS[timeframe]) - 1
    return candles[index] if index >= 0 else None


def _next_candle_index(
    candles: tuple[Candle, ...],
    decision_time: int,
    candle_times: tuple[int, ...] | None = None,
) -> int | None:
    times = candle_times or tuple(candle.time for candle in candles)
    index = bisect_left(times, decision_time)
    return index if index < len(candles) else None


def _entry_price(
    direction: str, candle: Candle, point: float, slippage_points: float = 0.0
) -> float:
    spread = max(0, candle.spread_points) * point
    slip = slippage_points * point
    return candle.open + spread + slip if direction == "BULLISH" else candle.open - slip


def _reprice_for_fill(
    proposal: SetupProposal,
    fill: float,
    spread_points: int,
    minimum_risk_reward: float,
) -> SetupProposal | None:
    if proposal.direction.value == "BULLISH":
        risk = fill - proposal.stop_loss
        reward = proposal.take_profit - fill
    else:
        risk = proposal.stop_loss - fill
        reward = fill - proposal.take_profit
    if risk <= 0 or reward <= 0:
        return None
    risk_reward = reward / risk
    if risk_reward < minimum_risk_reward:
        return None
    return replace(
        proposal,
        entry=fill,
        spread_points=spread_points,
        risk_reward=risk_reward,
    )


def _metrics(profits: tuple[float, ...]) -> BacktestMetrics:
    return metrics_from_profits(profits)
