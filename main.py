from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
import time
import uuid
from dataclasses import replace
from datetime import datetime, timezone

from config.logging_config import configure_logging, get_logger
from config.risk_limits import DEFAULT_RISK_LIMITS
from config.settings import Settings, load_settings
from config.strategy_config import TIMEFRAMES

logger = get_logger("golden_eye")


def _news_block_reasons(settings: Settings, now: int) -> tuple[str, ...]:
    from config.news_config import NewsConfig
    from news.calendar import build_calendar_provider
    from news.gate import NewsGate

    config = NewsConfig(
        max_calendar_staleness_seconds=getattr(settings.news, "max_staleness_seconds", 3600)
    )
    decision = NewsGate(config).evaluate(build_calendar_provider(settings).snapshot(now, config), now)
    if not decision.allow_new_entries:
        logger.warning("New entries blocked by news gate: %s", ", ".join(decision.reasons))
    return decision.reasons


def report_mode(settings: Settings) -> None:
    logger.info("Requested mode: %s", settings.core.trading_mode.value)
    logger.info("Effective mode: %s", settings.effective_mode.value)
    logger.info("Orders permitted: %s", settings.orders_permitted)
    if settings.mode_blockers:
        logger.info("Mode blockers: %s", ", ".join(settings.mode_blockers))


def check_mt5(settings: Settings) -> int:
    from connection.account_manager import AccountManager
    from connection.market_data import MarketData, MarketDataError
    from connection.mt5_connector import MT5ConnectionError, MT5Connector

    logger.info("Stage 2 read-only MT5 diagnostic starting")
    try:
        with MT5Connector(settings.mt5) as connector:
            manager = AccountManager(connector)
            account = manager.snapshot()
            logger.info(
                "Account login=%s server=%s mode=%s currency=%s balance=%.2f equity=%.2f",
                account.login,
                account.server,
                account.mode_label,
                account.currency,
                account.balance,
                account.equity,
            )

            symbol = settings.mt5.symbol
            spec = manager.require_tradeable_symbol(symbol)
            logger.info(
                "Symbol %s digits=%d contract=%.2f tick_size=%g tick_value=%.6f "
                "volume=[%g,%g] step=%g spread=%d pts broker_spread=%.2f",
                spec.symbol,
                spec.digits,
                spec.contract_size,
                spec.tick_size,
                spec.tick_value,
                spec.volume_min,
                spec.volume_max,
                spec.volume_step,
                spec.spread_points,
                spec.spread_price,
            )

            market_data = MarketData(connector)
            tick = market_data.fresh_tick(symbol, max_age_seconds=60)
            tick_age = tick.age_seconds(time.time() + connector.server_time_offset_seconds)
            logger.info(
                "Live %s bid=%.2f ask=%.2f spread=%.2f age=%.1fs",
                symbol,
                tick.bid,
                tick.ask,
                tick.spread_price,
                tick_age,
            )
            acceptable = market_data.spread_is_acceptable(
                tick, spec, DEFAULT_RISK_LIMITS.max_spread_points
            )
            logger.info(
                "Spread within %d-point limit: %s",
                DEFAULT_RISK_LIMITS.max_spread_points,
                acceptable,
            )

            for timeframe in TIMEFRAMES:
                candles = market_data.candles(symbol, timeframe, count=5)
                latest = candles[-1]
                logger.info(
                    "%s validated candles=%d latest=%s close=%.2f",
                    timeframe,
                    len(candles),
                    latest.server_time.isoformat(),
                    latest.close,
                )
    except (MT5ConnectionError, MarketDataError) as error:
        logger.error("MT5 diagnostic failed: %s", error)
        return 1
    logger.info("MT5 diagnostic completed without placing any orders")
    return 0


def sync_market_data(settings: Settings) -> int:
    from connection.market_data import MarketData, MarketDataError
    from connection.market_data_engine import MarketDataEngine
    from connection.mt5_connector import MT5ConnectionError, MT5Connector
    from connection.trading_sessions import DataQualityError
    from storage.database import configure_database, database_health

    configure_database(settings)
    logger.info("Database health: %s", database_health())
    symbol = settings.mt5.symbol
    try:
        with MT5Connector(settings.mt5) as connector:
            engine = MarketDataEngine(
                connector,
                MarketData(connector),
                holidays=settings.broker_holiday_dates,
                break_hours=settings.daily_break_hours,
                early_close_dates=settings.early_close_day_dates,
            )
            for timeframe, result in engine.sync_all(symbol).items():
                logger.info(
                    "Synced %s: fetched=%d inserted=%d latest=%s",
                    timeframe,
                    result.fetched,
                    result.inserted,
                    datetime.fromtimestamp(result.latest_candle_time, tz=timezone.utc).isoformat(),
                )
            for timeframe in TIMEFRAMES:
                report = engine.health(symbol, timeframe)
                logger.info(
                    "Health %s: candles=%d age=%.0fs missing=%d market_open=%s reliable=%s",
                    timeframe,
                    report.candle_count,
                    report.age_seconds or 0,
                    report.missing_candle_count,
                    report.market_open,
                    report.reliable,
                )
    except (MT5ConnectionError, MarketDataError, DataQualityError) as error:
        logger.error("Market data sync failed: %s", error)
        return 1
    logger.info("Market data sync completed without placing any orders")
    return 0


def analyse_market(settings: Settings) -> int:
    from connection.market_data import MarketData, MarketDataError
    from connection.market_data_engine import MarketDataEngine
    from connection.mt5_connector import MT5ConnectionError, MT5Connector
    from connection.trading_sessions import DataQualityError
    from intelligence.analyser import IntelligenceAnalyser
    from intelligence.fair_value_gaps import unmitigated_fvgs
    from storage.database import configure_database

    configure_database(settings)
    symbol = settings.mt5.symbol
    try:
        with MT5Connector(settings.mt5) as connector:
            engine = MarketDataEngine(
                connector,
                MarketData(connector),
                holidays=settings.broker_holiday_dates,
                break_hours=settings.daily_break_hours,
                early_close_dates=settings.early_close_day_dates,
            )
            engine.sync_all(symbol)
            report = IntelligenceAnalyser(engine, symbol).analyse()
            logger.info("Higher-timeframe levels: %d", len(report.higher_timeframe_levels))
            for timeframe, item in report.timeframes.items():
                logger.info(
                    "%s trend=%s structure=%d equal_levels=%d sweeps=%d open_fvg=%d "
                    "displacements=%d order_blocks=%d atr=%.2f volatility=%s",
                    timeframe,
                    item.trend.direction.value,
                    len(item.structure),
                    len(item.equal_levels),
                    len(item.sweeps),
                    len(unmitigated_fvgs(item.fair_value_gaps)),
                    len(item.displacements),
                    len(item.order_blocks),
                    item.volatility.latest_atr,
                    item.volatility.regime.value,
                )
    except (MT5ConnectionError, MarketDataError, DataQualityError) as error:
        logger.error("Market analysis failed: %s", error)
        return 1
    logger.info("Market analysis completed without placing any orders")
    return 0


def evaluate_strategy(settings: Settings) -> int:
    from config.strategy_config import DEFAULT_STRATEGY_CONFIG
    from connection.account_manager import AccountManager
    from connection.market_data import MarketData, MarketDataError
    from connection.market_data_engine import MarketDataEngine
    from connection.mt5_connector import MT5ConnectionError, MT5Connector
    from connection.trading_sessions import DataQualityError
    from intelligence.analyser import IntelligenceAnalyser
    from intelligence.session_behaviour import session_for_time
    from storage.database import configure_database
    from strategy.strategy_engine import StrategyContext, StrategyEngine

    configure_database(settings)
    symbol = settings.mt5.symbol
    try:
        with MT5Connector(settings.mt5) as connector:
            market_data = MarketData(connector)
            engine = MarketDataEngine(
                connector,
                market_data,
                holidays=settings.broker_holiday_dates,
                break_hours=settings.daily_break_hours,
                early_close_dates=settings.early_close_day_dates,
            )
            engine.sync_all(symbol)
            report = IntelligenceAnalyser(engine, symbol).analyse()
            tick = market_data.fresh_tick(symbol, max_age_seconds=60)
            spec = AccountManager(connector).symbol_spec(symbol)
            context = StrategyContext(
                price=tick.mid,
                spread_points=int(round(tick.spread_price / spec.point)),
                server_time=tick.time,
                session=session_for_time(tick.time),
            )
            result = StrategyEngine(DEFAULT_STRATEGY_CONFIG).evaluate(report, context)
            for proposal in result.proposals:
                logger.info(
                    "Proposal %s %s score=%d entry=%.2f stop=%.2f target=%.2f rr=%.2f "
                    "stop_basis=%s target_basis=%s session=%s spread=%d",
                    proposal.symbol,
                    proposal.direction.value,
                    proposal.score,
                    proposal.entry,
                    proposal.stop_loss,
                    proposal.take_profit,
                    proposal.risk_reward,
                    proposal.stop_basis,
                    proposal.target_basis,
                    proposal.session,
                    proposal.spread_points,
                )
                logger.info(
                    "Proposal evidence: confirmations=%s structure=%s liquidity=%s %s",
                    ",".join(proposal.confirmations),
                    proposal.market_structure,
                    proposal.liquidity_conditions,
                    proposal.fvg_info,
                )
            if not result.proposals:
                logger.info("No proposal met the minimum score and confirmation rules")
            for rejection in result.rejected:
                logger.info(
                    "Rejected %s score=%d reasons=%s",
                    rejection.direction.value,
                    rejection.score,
                    ",".join(rejection.reasons),
                )
    except (MT5ConnectionError, MarketDataError, DataQualityError) as error:
        logger.error("Strategy evaluation failed: %s", error)
        return 1
    logger.info("Strategy evaluation completed without placing any orders")
    return 0


def evaluate_risk(settings: Settings) -> int:
    from config.strategy_config import DEFAULT_STRATEGY_CONFIG
    from connection.account_manager import AccountManager
    from connection.market_data import MarketData, MarketDataError
    from connection.market_data_engine import MarketDataEngine
    from connection.mt5_connector import MT5ConnectionError, MT5Connector
    from connection.trading_sessions import DataQualityError
    from intelligence.analyser import IntelligenceAnalyser
    from intelligence.session_behaviour import session_for_time
    from risk.models import RiskContext
    from risk.risk_engine import RiskEngine
    from monitoring.emergency_stop import EmergencyStopStore
    from storage.database import configure_database, session_factory
    from strategy.strategy_engine import StrategyContext, StrategyEngine

    configure_database(settings)
    symbol = settings.mt5.symbol
    try:
        with MT5Connector(settings.mt5) as connector:
            market_data = MarketData(connector)
            engine = MarketDataEngine(
                connector,
                market_data,
                holidays=settings.broker_holiday_dates,
                break_hours=settings.daily_break_hours,
                early_close_dates=settings.early_close_day_dates,
            )
            engine.sync_all(symbol)
            report = IntelligenceAnalyser(engine, symbol).analyse()
            tick = market_data.fresh_tick(symbol, max_age_seconds=60)
            account_manager = AccountManager(connector)
            account = account_manager.snapshot()
            spec = account_manager.require_tradeable_symbol(symbol)
            context = StrategyContext(
                price=tick.mid,
                spread_points=int(round(tick.spread_price / spec.point)),
                server_time=tick.time,
                session=session_for_time(tick.time),
            )
            strategy_result = StrategyEngine(DEFAULT_STRATEGY_CONFIG).evaluate(report, context)
            risk_context = RiskContext(
                balance=account.balance,
                equity=account.equity,
                open_positions=account_manager.open_position_count(),
                trades_today=0,
                realized_pnl_today=0.0,
                realized_pnl_week=0.0,
                consecutive_losses=0,
                spread_points=context.spread_points,
                emergency_stop=EmergencyStopStore(session_factory()).is_active(),
                news_block_reasons=_news_block_reasons(settings, tick.time),
            )

            if not strategy_result.proposals:
                logger.info("No strategy proposal is available for risk evaluation")
            for proposal in strategy_result.proposals:
                risk_result = RiskEngine().evaluate(proposal, risk_context, spec)
                for approved in risk_result.approved:
                    logger.info(
                        "Risk APPROVED %s %s lots=%.2f risk=%.2f stop_distance=%.2f "
                        "entry=%.2f stop=%.2f target=%.2f",
                        approved.proposal.symbol,
                        approved.proposal.direction.value,
                        approved.lot_size,
                        approved.risk_amount,
                        approved.stop_distance,
                        approved.proposal.entry,
                        approved.proposal.stop_loss,
                        approved.proposal.take_profit,
                    )
                for rejected in risk_result.rejected:
                    logger.info(
                        "Risk REJECTED %s %s reasons=%s",
                        rejected.proposal.symbol,
                        rejected.proposal.direction.value,
                        ",".join(rejected.reasons),
                    )
            for rejection in strategy_result.rejected:
                logger.info(
                    "Strategy REJECTED %s reasons=%s",
                    rejection.direction.value,
                    ",".join(rejection.reasons),
                )
    except (MT5ConnectionError, MarketDataError, DataQualityError) as error:
        logger.error("Risk evaluation failed: %s", error)
        return 1
    logger.info("Risk evaluation completed without placing any orders")
    return 0


def execute_dry_run(settings: Settings) -> int:
    from config.strategy_config import DEFAULT_STRATEGY_CONFIG
    from connection.account_manager import AccountManager
    from connection.market_data import MarketData, MarketDataError
    from connection.market_data_engine import MarketDataEngine
    from connection.mt5_connector import MT5ConnectionError, MT5Connector
    from connection.trading_sessions import DataQualityError
    from execution.execution_engine import ExecutionContext, ExecutionEngine
    from intelligence.analyser import IntelligenceAnalyser
    from intelligence.session_behaviour import session_for_time
    from risk.models import RiskContext
    from risk.risk_engine import RiskEngine
    from monitoring.emergency_stop import EmergencyStopStore
    from storage.database import configure_database, session_factory
    from storage.trade_journal import JournalEvent, TradeJournal
    from strategy.strategy_engine import StrategyContext, StrategyEngine

    configure_database(settings)
    journal = TradeJournal(session_factory())
    run_id = uuid.uuid4().hex
    symbol = settings.mt5.symbol
    try:
        with MT5Connector(settings.mt5) as connector:
            market_data = MarketData(connector)
            engine = MarketDataEngine(
                connector,
                market_data,
                holidays=settings.broker_holiday_dates,
                break_hours=settings.daily_break_hours,
                early_close_dates=settings.early_close_day_dates,
            )
            engine.sync_all(symbol)
            report = IntelligenceAnalyser(engine, symbol).analyse()
            tick = market_data.fresh_tick(symbol, max_age_seconds=60)
            account_manager = AccountManager(connector)
            account = account_manager.snapshot()
            spec = account_manager.require_tradeable_symbol(symbol)
            context = StrategyContext(
                price=tick.mid,
                spread_points=int(round(tick.spread_price / spec.point)),
                server_time=tick.time,
                session=session_for_time(tick.time),
            )
            strategy_result = StrategyEngine(DEFAULT_STRATEGY_CONFIG).evaluate(report, context)
            risk_context = RiskContext(
                balance=account.balance,
                equity=account.equity,
                open_positions=account_manager.open_position_count(symbol),
                trades_today=0,
                realized_pnl_today=0.0,
                realized_pnl_week=0.0,
                consecutive_losses=0,
                spread_points=context.spread_points,
                emergency_stop=EmergencyStopStore(session_factory()).is_active(),
                news_block_reasons=_news_block_reasons(settings, tick.time),
            )
            executor = ExecutionEngine(connector, settings)
            positions = executor.open_positions(symbol)
            logger.info("Open positions for %s: %d", symbol, len(positions))
            for position in positions:
                journal.record(
                    JournalEvent(
                        event_key=f"{run_id}:position:{position.ticket}",
                        event_type="position_snapshot",
                        event_time=int(time.time()),
                        symbol=position.symbol,
                        direction=position.direction.value,
                        status="open",
                        ticket=position.ticket,
                        volume=position.volume,
                        entry=position.price_open,
                        stop_loss=position.stop_loss,
                        take_profit=position.take_profit,
                        profit=position.profit,
                    )
                )
                logger.info(
                    "Position ticket=%d %s volume=%.2f open=%.2f sl=%.2f tp=%.2f profit=%.2f",
                    position.ticket,
                    position.direction.value,
                    position.volume,
                    position.price_open,
                    position.stop_loss,
                    position.take_profit,
                    position.profit,
                )

            if not strategy_result.proposals:
                logger.info("No strategy proposal is available for execution validation")
            for rejection in strategy_result.rejected:
                journal.record(
                    JournalEvent(
                        event_key=f"{run_id}:strategy-rejected:{rejection.direction.value}",
                        event_type="strategy_rejection",
                        event_time=rejection.created_at,
                        symbol=rejection.symbol,
                        direction=rejection.direction.value,
                        status="rejected",
                        score=rejection.score,
                        details={"reasons": rejection.reasons},
                    )
                )
            for proposal in strategy_result.proposals:
                journal.record(
                    JournalEvent(
                        event_key=f"{run_id}:proposal:{proposal.direction.value}",
                        event_type="strategy_proposal",
                        event_time=int(time.time()),
                        symbol=proposal.symbol,
                        direction=proposal.direction.value,
                        status="proposed",
                        score=proposal.score,
                        entry=proposal.entry,
                        stop_loss=proposal.stop_loss,
                        take_profit=proposal.take_profit,
                        details={
                            "confirmations": proposal.confirmations,
                            "setup_time": proposal.setup_time,
                            "risk_reward": proposal.risk_reward,
                        },
                    )
                )
                risk_result = RiskEngine().evaluate(proposal, risk_context, spec)
                for approved in risk_result.approved:
                    journal.record(
                        JournalEvent(
                            event_key=f"{run_id}:risk-approved:{proposal.direction.value}",
                            event_type="risk_decision",
                            event_time=int(time.time()),
                            symbol=proposal.symbol,
                            direction=proposal.direction.value,
                            status="approved",
                            score=proposal.score,
                            volume=approved.lot_size,
                            entry=proposal.entry,
                            stop_loss=proposal.stop_loss,
                            take_profit=proposal.take_profit,
                            risk_amount=approved.risk_amount,
                        )
                    )
                for rejected in risk_result.rejected:
                    journal.record(
                        JournalEvent(
                            event_key=f"{run_id}:risk-rejected:{proposal.direction.value}",
                            event_type="risk_decision",
                            event_time=int(time.time()),
                            symbol=proposal.symbol,
                            direction=proposal.direction.value,
                            status="rejected",
                            score=proposal.score,
                            entry=proposal.entry,
                            stop_loss=proposal.stop_loss,
                            take_profit=proposal.take_profit,
                            details={"reasons": rejected.reasons},
                        )
                    )
                decisions = executor.execute_approved(
                    risk_result.approved,
                    spec,
                    ExecutionContext(
                        dry_run=True,
                        market_open=True,
                        emergency_stop=EmergencyStopStore(session_factory()).is_active(),
                    ),
                )
                for approved in risk_result.approved:
                    logger.info(
                        "Risk approved %s %s lots=%.2f risk=%.2f",
                        approved.proposal.symbol,
                        approved.proposal.direction.value,
                        approved.lot_size,
                        approved.risk_amount,
                    )
                for decision in decisions:
                    journal.record(
                        JournalEvent(
                            event_key=f"{run_id}:execution:{proposal.direction.value}",
                            event_type="execution",
                            event_time=int(time.time()),
                            symbol=decision.request.symbol,
                            direction=decision.request.direction.value,
                            status="sent" if decision.sent else "not_sent",
                            ticket=decision.order_ticket,
                            volume=decision.request.lot_size,
                            entry=decision.validation.normalized_entry,
                            stop_loss=decision.validation.normalized_stop_loss,
                            take_profit=decision.validation.normalized_take_profit,
                            details={
                                "dry_run": decision.dry_run,
                                "retcode": decision.retcode,
                                "comment": decision.comment,
                                "reasons": decision.reasons,
                            },
                        )
                    )
                    logger.info(
                        "Execution %s sent=%s dry_run=%s comment=%s reasons=%s",
                        decision.request.direction.value,
                        decision.sent,
                        decision.dry_run,
                        decision.comment,
                        ",".join(decision.reasons) or "-",
                    )
                for rejected in risk_result.rejected:
                    logger.info(
                        "Risk rejected %s reasons=%s",
                        rejected.proposal.direction.value,
                        ",".join(rejected.reasons),
                    )
    except (MT5ConnectionError, MarketDataError, DataQualityError) as error:
        logger.error("Execution dry-run failed: %s", error)
        return 1
    logger.info("Execution dry-run completed without placing any orders")
    return 0


def report_journal(settings: Settings) -> int:
    from analytics.performance import summarize_performance
    from storage.database import configure_database, session_factory
    from storage.trade_journal import TradeJournal

    configure_database(settings)
    journal = TradeJournal(session_factory())
    summary = summarize_performance(journal)
    logger.info(
        "Journal events=%d proposals=%d risk_decisions=%d executions=%d "
        "position_snapshots=%d closed_trades=%d wins=%d losses=%d breakeven=%d "
        "win_rate=%.1f%% net=%.2f profit_factor=%s max_drawdown=%.2f",
        journal.count(),
        journal.count("strategy_proposal"),
        journal.count("risk_decision"),
        journal.count("execution"),
        journal.count("position_snapshot"),
        summary.closed_trades,
        summary.wins,
        summary.losses,
        summary.breakeven,
        summary.win_rate * 100,
        summary.net_profit,
        f"{summary.profit_factor:.2f}" if summary.profit_factor is not None else "n/a",
        summary.maximum_drawdown,
    )
    return 0


def sync_trade_history(settings: Settings) -> int:
    from connection.mt5_connector import MT5ConnectionError, MT5Connector
    from storage.database import configure_database, session_factory
    from storage.trade_history_sync import sync_closed_trade_history
    from storage.trade_journal import TradeJournal

    configure_database(settings)
    journal = TradeJournal(session_factory())
    try:
        with MT5Connector(settings.mt5) as connector:
            inserted = sync_closed_trade_history(
                connector, journal, symbol=settings.mt5.symbol
            )
    except MT5ConnectionError as error:
        logger.error("Trade history sync failed: %s", error)
        return 1
    logger.info("Imported %d new closed trades from MT5 history", inserted)
    return report_journal(settings)


def run_backtest(
    settings: Settings,
    max_bars: int,
    *,
    require_pass: bool = False,
    m5_bars: int = 12_550,
    with_walk_forward: bool = False,
    json_report: bool = False,
) -> int:
    from backtesting.backtest_engine import BacktestEngine
    from backtesting.broker_hours import BrokerHours
    from backtesting.data import load_historical_dataset
    from backtesting.validation import evaluate_validation
    from backtesting.walk_forward import run_walk_forward
    from connection.market_data import MarketDataError
    from connection.mt5_connector import MT5ConnectionError

    if max_bars < 1:
        logger.error("Backtest bar count must be positive")
        return 1
    broker_hours = BrokerHours(
        settings.broker_holiday_dates,
        settings.daily_break_hours,
        settings.early_close_day_dates,
    )
    try:
        dataset = load_historical_dataset(settings, m5_bars=m5_bars)
        factory = lambda: BacktestEngine(  # noqa: E731
            initial_balance=dataset.initial_balance,
            broker_hours=broker_hours,
            embargo_hours=48,
        )
        result = factory().run(dataset.symbol, dataset.candles, dataset.spec, max_bars=max_bars)
        if with_walk_forward:
            result = replace(result, walk_forward=run_walk_forward(factory, dataset))
    except (MT5ConnectionError, MarketDataError, ValueError) as error:
        logger.error("Backtest failed: %s", error)
        return 1

    logger.info(
        "Backtest %s bars=%d proposals=%d strategy_rejections=%d risk_rejections=%d "
        "trades=%d initial_balance=%.2f final_balance=%.2f",
        result.symbol,
        result.bars_evaluated,
        result.proposals,
        result.strategy_rejections,
        result.risk_rejections,
        len(result.trades),
        result.initial_balance,
        result.final_balance,
    )
    report = evaluate_validation(result)
    performance = result.performance
    if performance is not None:
        _log_backtest_metrics("overall", performance.overall)
        for label, metrics in performance.by_split.items():
            _log_backtest_metrics(f"split_{label}", metrics)
        for month, metrics in performance.by_month:
            _log_backtest_metrics(f"month_{month}", metrics)
        for session, metrics in performance.by_session.items():
            _log_backtest_metrics(f"session_{session}", metrics)
        for condition, metrics in performance.by_market_condition.items():
            _log_backtest_metrics(f"condition_{condition}", metrics)
        logger.info("Daily performance rows=%d", len(performance.by_day))
    if result.walk_forward is not None:
        for fold in result.walk_forward.folds:
            _log_backtest_metrics(f"walk_forward_fold_{fold.test_start}", fold.metrics)
        logger.info(
            "Walk-forward consistency: passed=%s positive=%d controlled=%d/%d",
            result.walk_forward.consistency_passed,
            result.walk_forward.positive_expectancy_folds,
            result.walk_forward.drawdown_controlled_folds,
            len(result.walk_forward.folds),
        )
    logger.info(
        "Backtest cost model: commission=%.2f USD/lot slippage=%.1f pts "
        "swap_long=%.2f swap_short=%.2f USD/lot/night; data_quality=%s; "
        "risk_rejections=%s; strategy_rejections=%s",
        result.costs.commission_per_lot,
        result.costs.slippage_points,
        result.costs.swap_long_per_lot,
        result.costs.swap_short_per_lot,
        result.data_quality,
        result.risk_rejection_reasons,
        result.strategy_rejection_reasons,
    )
    logger.info("Stage 9 validation verdict: %s", report.verdict)
    for check in report.checks:
        log = logger.info if check.passed else logger.error
        log("Validation %s: %s (%s)", check.name, "PASS" if check.passed else "FAIL", check.detail)
    if json_report:
        payload = {
            "symbol": result.symbol,
            "initial_balance": result.initial_balance,
            "final_balance": result.final_balance,
            "bars_evaluated": result.bars_evaluated,
            "proposals": result.proposals,
            "costs": result.costs.__dict__,
            "data_quality": dict(result.data_quality),
            "risk_rejection_reasons": dict(result.risk_rejection_reasons),
            "strategy_rejection_reasons": dict(result.strategy_rejection_reasons),
            "performance": {
                "overall": performance.overall.__dict__ if performance else {},
                "by_split": {k: v.__dict__ for k, v in performance.by_split.items()} if performance else {},
                "by_month": {k: v.__dict__ for k, v in performance.by_month} if performance else {},
                "by_day": {k: v.__dict__ for k, v in performance.by_day} if performance else {},
                "by_session": {k: v.__dict__ for k, v in performance.by_session.items()} if performance else {},
                "by_market_condition": {k: v.__dict__ for k, v in performance.by_market_condition.items()} if performance else {},
            },
            "walk_forward": {
                "consistency_passed": result.walk_forward.consistency_passed,
                "positive_expectancy_folds": result.walk_forward.positive_expectancy_folds,
                "folds": [item.metrics.__dict__ for item in result.walk_forward.folds],
            } if result.walk_forward else None,
            "validation": {
                "verdict": report.verdict,
                "failures": list(report.failures),
                "diagnostics": dict(report.diagnostics),
            },
        }
        print(json.dumps(payload, indent=2, default=str))
    logger.info(
        "Backtest completed using historical bars only; no orders were placed. "
        "Bid/ask spread, adverse slippage, commissions and overnight swaps are modeled."
    )
    if require_pass and not report.passed:
        return 1
    return 0


def _log_backtest_metrics(label: str, metrics) -> None:
    logger.info(
        "%s trades=%d wins=%d losses=%d net=%.2f expectancy=%.2f win_rate=%.1f%% "
        "profit_factor=%s avg_win=%.2f avg_loss=%.2f avg_rr=%.2f "
        "max_dd=%.2f max_consec_losses=%d costs=%.2f (commission=%.2f slippage=%.2f swap=%.2f spread=%.2f)",
        label,
        metrics.trades,
        metrics.wins,
        metrics.losses,
        metrics.net_profit,
        metrics.expectancy,
        metrics.win_rate * 100,
        f"{metrics.profit_factor:.2f}" if metrics.profit_factor is not None else "n/a",
        metrics.average_win,
        metrics.average_loss,
        metrics.average_reward_to_risk,
        metrics.maximum_drawdown,
        metrics.max_consecutive_losses,
        metrics.total_transaction_costs,
        metrics.total_commission,
        metrics.total_slippage,
        metrics.total_swap,
        metrics.total_spread,
    )


def run_robustness_check(
    settings: Settings,
    max_decisions: int,
    *,
    m5_bars: int = 50_000,
    json_report: bool = False,
) -> int:
    from backtesting.broker_hours import BrokerHours
    from backtesting.data import load_historical_dataset
    from backtesting.robustness import run_robustness
    from connection.market_data import MarketDataError
    from connection.mt5_connector import MT5ConnectionError

    if max_decisions < 1:
        logger.error("Robustness decision count must be positive")
        return 1
    broker_hours = BrokerHours(
        settings.broker_holiday_dates,
        settings.daily_break_hours,
        settings.early_close_day_dates,
    )
    try:
        dataset = load_historical_dataset(settings, m5_bars=m5_bars)
        report = run_robustness(
            dataset,
            broker_hours=broker_hours,
            max_decisions=max_decisions,
        )
    except (MT5ConnectionError, MarketDataError, ValueError) as error:
        logger.error("Robustness check failed: %s", error)
        return 1

    for outcome in report.cost_scenarios + report.split_scenarios:
        log = logger.info if outcome.verdict == "PASS" else logger.error
        log(
            "Robustness %s: %s trades=%d net=%.2f expectancy=%.2f costs=%.2f dd=%.2f "
            "wf_positive=%d/%d wf_controlled=%d/%d failures=%s",
            outcome.name,
            outcome.verdict,
            outcome.trades,
            outcome.net_profit,
            outcome.expectancy,
            outcome.total_transaction_costs,
            outcome.maximum_drawdown,
            outcome.walk_forward_positive,
            outcome.walk_forward_folds,
            outcome.walk_forward_controlled,
            outcome.walk_forward_folds,
            list(outcome.failures),
        )
    logger.info(
        "Robustness summary: robust=%s passed=%d/%d costs=%s splits=%s",
        report.robust,
        report.passed_scenarios,
        report.total_scenarios,
        report.all_costs_passed,
        report.all_splits_passed,
    )
    if json_report:
        print(json.dumps(report.to_dict(), indent=2, default=str))
    logger.info("Robustness check completed using historical bars only; no orders were placed.")
    return 0 if report.baseline_passed else 1


def run_advisory(settings: Settings, *, json_report: bool = False) -> int:
    import time

    from ai.advisor import AdvisoryEngine
    from config.strategy_config import DEFAULT_STRATEGY_CONFIG
    from connection.account_manager import AccountManager
    from connection.market_data import MarketData, MarketDataError
    from connection.market_data_engine import MarketDataEngine
    from connection.mt5_connector import MT5ConnectionError, MT5Connector
    from connection.trading_sessions import DataQualityError
    from intelligence.analyser import IntelligenceAnalyser
    from intelligence.session_behaviour import session_for_time
    from monitoring.health_monitor import run_monitor_once
    from risk.models import RiskContext
    from risk.risk_engine import RiskEngine
    from strategy.strategy_engine import StrategyContext, StrategyEngine

    try:
        monitor = run_monitor_once(settings)
        with MT5Connector(settings.mt5) as connector:
            market_data = MarketData(connector)
            engine = MarketDataEngine(
                connector,
                market_data,
                holidays=settings.broker_holiday_dates,
                break_hours=settings.daily_break_hours,
                early_close_dates=settings.early_close_day_dates,
            )
            symbol = settings.mt5.symbol
            engine.sync_all(symbol)
            report = IntelligenceAnalyser(engine, symbol).analyse()
            tick = market_data.fresh_tick(symbol, max_age_seconds=60)
            account_manager = AccountManager(connector)
            account = account_manager.snapshot()
            spec = account_manager.require_tradeable_symbol(symbol)
            spread_points = int(round(tick.spread_price / spec.point))
            strategy_result = StrategyEngine(DEFAULT_STRATEGY_CONFIG).evaluate(
                report,
                StrategyContext(
                    price=tick.mid,
                    spread_points=spread_points,
                    server_time=tick.time,
                    session=session_for_time(tick.time),
                ),
            )
            risk_result = RiskEngine().evaluate(
                strategy_result.proposals[0],
                RiskContext(
                    balance=account.balance,
                    equity=account.equity,
                    open_positions=account_manager.open_position_count(),
                    trades_today=0,
                    realized_pnl_today=0.0,
                    realized_pnl_week=0.0,
                    consecutive_losses=0,
                    spread_points=spread_points,
                    emergency_stop=monitor.emergency_stop.active,
                    news_block_reasons=_news_block_reasons(settings, tick.time),
                ),
                spec,
            ) if strategy_result.proposals else None
            advisory = AdvisoryEngine().interpret_market(
                symbol=symbol,
                report=report,
                strategy_result=strategy_result,
                risk_approvals=risk_result.approved if risk_result else (),
                risk_rejections=risk_result.rejected if risk_result else (),
                health_ok=monitor.healthy,
                emergency_stop_active=monitor.emergency_stop.active,
                spread_points=spread_points,
                generated_at=int(time.time()),
            )
    except (MT5ConnectionError, MarketDataError, DataQualityError) as error:
        logger.error("Advisory failed: %s", error)
        return 1

    for note in advisory.notes:
        log = logger.error if note.severity == "blocked" else logger.info
        log("Advisory [%s/%s] %s evidence=%s", note.category, note.severity, note.message, note.evidence)
    if json_report:
        print(json.dumps(advisory.to_dict(), indent=2, default=str))
    logger.info("Advisory completed: %s", advisory.disclaimer)
    return 0


def run_advisory_validation(
    settings: Settings,
    *,
    max_decisions: int = 6000,
    m5_bars: int = 50_000,
    json_report: bool = False,
) -> int:
    import time

    from ai.advisor import AdvisoryEngine
    from backtesting.backtest_engine import BacktestEngine
    from backtesting.broker_hours import BrokerHours
    from backtesting.data import load_historical_dataset
    from backtesting.robustness import run_robustness
    from backtesting.validation import evaluate_validation
    from backtesting.walk_forward import run_walk_forward
    from connection.market_data import MarketDataError
    from connection.mt5_connector import MT5ConnectionError

    if max_decisions < 1:
        logger.error("Advisory validation decision count must be positive")
        return 1
    broker_hours = BrokerHours(
        settings.broker_holiday_dates,
        settings.daily_break_hours,
        settings.early_close_day_dates,
    )
    try:
        dataset = load_historical_dataset(settings, m5_bars=m5_bars)
        cache: dict[int, object] = {}
        factory = lambda: BacktestEngine(  # noqa: E731
            initial_balance=dataset.initial_balance,
            broker_hours=broker_hours,
            embargo_hours=48,
            analysis_cache=cache,
        )
        result = factory().run(dataset.symbol, dataset.candles, dataset.spec, max_bars=max_decisions)
        result = replace(result, walk_forward=run_walk_forward(factory, dataset))
        validation_report = evaluate_validation(result)
        robustness_report = run_robustness(
            dataset,
            broker_hours=broker_hours,
            max_decisions=max_decisions,
            analysis_cache=cache,
        )
        advisory = AdvisoryEngine().interpret_validation(
            symbol=dataset.symbol,
            validation_report=validation_report,
            robustness_report=robustness_report,
            generated_at=int(time.time()),
        )
    except (MT5ConnectionError, MarketDataError, ValueError) as error:
        logger.error("Advisory validation failed: %s", error)
        return 1

    for note in advisory.notes:
        log = logger.error if note.severity == "blocked" else logger.info
        log("Advisory [%s/%s] %s evidence=%s", note.category, note.severity, note.message, note.evidence)
    if json_report:
        print(json.dumps(advisory.to_dict(), indent=2, default=str))
    logger.info("Advisory validation completed: %s", advisory.disclaimer)
    return 0


def run_forward_record(settings: Settings, *, json_report: bool = False) -> int:
    import time

    from config.strategy_config import DEFAULT_STRATEGY_CONFIG
    from connection.account_manager import AccountManager
    from connection.market_data import MarketData, MarketDataError
    from connection.market_data_engine import MarketDataEngine
    from connection.mt5_connector import MT5ConnectionError, MT5Connector
    from connection.trading_sessions import TIMEFRAME_SECONDS
    from forward.evidence import (
        ForwardDecision,
        ForwardLedger,
        paper_decision_key,
    )
    from intelligence.analyser import IntelligenceAnalyser
    from intelligence.session_behaviour import session_for_time
    from monitoring.health_monitor import run_monitor_once
    from risk.models import RiskContext
    from risk.risk_engine import RiskEngine
    from risk.streaks import daily_consecutive_losses
    from storage.database import configure_database, session_factory
    from strategy.strategy_engine import StrategyContext, StrategyEngine

    if sync_market_data(settings) != 0:
        return 1
    configure_database(settings)
    monitor = run_monitor_once(settings)
    if not monitor.healthy or monitor.emergency_stop.active:
        logger.error("Forward decision skipped: monitoring unhealthy or emergency stop active")
        return 1

    symbol = settings.mt5.symbol
    ledger = ForwardLedger(session_factory(), symbol)
    try:
        with MT5Connector(settings.mt5) as connector:
            market_data = MarketData(connector)
            engine = MarketDataEngine(
                connector,
                market_data,
                holidays=settings.broker_holiday_dates,
                break_hours=settings.daily_break_hours,
                early_close_dates=settings.early_close_day_dates,
            )
            report = IntelligenceAnalyser(engine, symbol).analyse()
            tick = market_data.fresh_tick(symbol, max_age_seconds=60)
            account_manager = AccountManager(connector)
            account = account_manager.snapshot()
            spec = account_manager.require_tradeable_symbol(symbol)
            spread_points = max(
                int(round(tick.spread_price / spec.point)), spec.spread_points
            )
            setup_timeframe = DEFAULT_STRATEGY_CONFIG.setup_timeframe
            last_closed = report.timeframes[setup_timeframe].candles[-1]
            decision_time = last_closed.time + TIMEFRAME_SECONDS[setup_timeframe]
            server_now = int(time.time() + connector.server_time_offset_seconds)
            open_positions = account_manager.open_position_count()

        if decision_time + 300 < server_now:
            ledger.record_skip(
                decision_time=decision_time,
                reason="decision_window_missed",
                details={
                    "decision_server_time": decision_time,
                    "server_now": server_now,
                    "reason": "Run --forward-record within 5 minutes of an H1 candle close.",
                },
            )
            logger.info("Forward decision skipped: H1 close window already missed")
            return 0

        strategy_result = StrategyEngine(DEFAULT_STRATEGY_CONFIG).evaluate(
            report,
            StrategyContext(
                price=tick.mid,
                spread_points=spread_points,
                server_time=tick.time,
                session=session_for_time(tick.time),
            ),
        )
        decision_day = datetime.fromtimestamp(decision_time, tz=timezone.utc).date()
        day_start = int(
            datetime(decision_day.year, decision_day.month, decision_day.day, tzinfo=timezone.utc).timestamp()
        )
        week_start_day = decision_day.fromordinal(decision_day.toordinal() - decision_day.isoweekday() + 1)
        week_start = int(
            datetime(
                week_start_day.year,
                week_start_day.month,
                week_start_day.day,
                tzinfo=timezone.utc,
            ).timestamp()
        )
        risk_context = RiskContext(
            balance=account.balance,
            equity=account.equity,
            open_positions=open_positions,
            trades_today=ledger.today_decision_count(day_start),
            realized_pnl_today=ledger.realized_profit_since(day_start),
            realized_pnl_week=ledger.realized_profit_since(week_start),
            consecutive_losses=daily_consecutive_losses(ledger.closed_outcomes(), decision_day),
            spread_points=spread_points,
            emergency_stop=False,
            news_block_reasons=_news_block_reasons(settings, tick.time),
        )
        risk_result = (
            RiskEngine().evaluate(
                strategy_result.proposals[0], risk_context, spec
            )
            if strategy_result.proposals
            else None
        )
        rejected_items = (
            strategy_result.rejected
            if not strategy_result.proposals
            else (risk_result.rejected if risk_result else ())
        )
        skip_reasons = {
            ", ".join(reasons): count
            for reasons, count in Counter(
                rejected.reasons for rejected in rejected_items
            ).most_common()
        }
        if not risk_result or not risk_result.approved:
            reason = "strategy_rejected" if not strategy_result.proposals else "risk_rejected"
            ledger.record_skip(
                decision_time=decision_time,
                reason=reason,
                details={
                    "decision_server_time": decision_time,
                    "spread_points": spread_points,
                    "rejection_reasons": skip_reasons,
                },
            )
            logger.info("Forward decision recorded as %s reasons=%s", reason, skip_reasons)
            return 0

        approval = risk_result.approved[0]
        proposal = approval.proposal
        setup = report.timeframes[setup_timeframe]
        decision = ForwardDecision(
            event_key=paper_decision_key(
                symbol=symbol,
                decision_time=decision_time,
                direction=proposal.direction.value,
                score=proposal.score,
                stop_loss=proposal.stop_loss,
                take_profit=proposal.take_profit,
            ),
            decision_time=decision_time,
            symbol=symbol,
            direction=proposal.direction.value,
            score=proposal.score,
            lot_size=approval.lot_size,
            planned_entry=tick.mid,
            stop_loss=proposal.stop_loss,
            take_profit=proposal.take_profit,
            risk_amount=approval.risk_amount,
            status="pending",
            details={
                "decision_server_time": decision_time,
                "generated_at_server": server_now,
                "planned_entry": tick.mid,
                "spread_points": spread_points,
                "session": session_for_time(decision_time),
                "volatility_regime": setup.volatility.regime.value,
                "market_condition": (
                    f"{setup.trend.direction.value}_{setup.volatility.regime.value}"
                ),
                "h1_atr": report.timeframes["H1"].volatility.latest_atr,
                "risk_amount": approval.risk_amount,
                "stop_distance": approval.stop_distance,
                "costs": {
                    "commission_per_lot": 7.0,
                    "slippage_points": 10.0,
                    "swap_long_per_lot": spec.swap_long_cost_per_lot or 12.6,
                    "swap_short_per_lot": spec.swap_short_cost_per_lot or 4.6,
                },
            },
        )
        inserted = ledger.record_decision(decision)
    except (MT5ConnectionError, MarketDataError) as error:
        logger.error("Forward decision recording failed: %s", error)
        return 1

    logger.info(
        "Forward paper decision %s: %s %s lot=%.2f stop=%.2f target=%.2f",
        "recorded" if inserted else "already recorded",
        decision.direction,
        symbol,
        decision.lot_size,
        decision.stop_loss,
        decision.take_profit,
    )
    if json_report:
        print(json.dumps({"event_key": decision.event_key, "inserted": inserted}, indent=2))
    return 0


def run_forward_resolve(settings: Settings, *, json_report: bool = False) -> int:
    from backtesting.broker_hours import BrokerHours
    from backtesting.models import BacktestCosts
    from connection.account_manager import AccountManager
    from connection.market_data import MarketData, MarketDataError
    from connection.mt5_connector import MT5ConnectionError, MT5Connector
    from forward.evidence import ForwardLedger, resolve_paper_trade
    from storage.database import configure_database, session_factory

    configure_database(settings)
    symbol = settings.mt5.symbol
    ledger = ForwardLedger(session_factory(), symbol)
    pending = ledger.pending()
    if not pending:
        logger.info("No pending forward paper decisions to resolve")
        if json_report:
            print(json.dumps({"resolved": [], "awaiting": 0}, indent=2))
        return 0

    try:
        with MT5Connector(settings.mt5) as connector:
            market_data = MarketData(connector)
            spec = AccountManager(connector).require_tradeable_symbol(symbol)
            m5 = market_data.candles(symbol, "M5", 50_000)
    except (MT5ConnectionError, MarketDataError) as error:
        logger.error("Forward resolution failed: %s", error)
        return 1

    broker_hours = BrokerHours(
        settings.broker_holiday_dates,
        settings.daily_break_hours,
        settings.early_close_day_dates,
    )
    costs = BacktestCosts(
        swap_long_per_lot=spec.swap_long_cost_per_lot or 12.6,
        swap_short_per_lot=spec.swap_short_cost_per_lot or 4.6,
    )
    resolved: list[dict[str, object]] = []
    awaiting = 0
    for decision in pending:
        outcome = resolve_paper_trade(
            decision, m5, spec, costs=costs, broker_hours=broker_hours
        )
        if outcome is None:
            awaiting += 1
            continue
        applied = ledger.apply_outcome(decision.event_key, outcome)
        if applied:
            resolved.append(
                {
                    "event_key": decision.event_key,
                    "decision_time": decision.decision_time,
                    "status": outcome.status,
                    "reason": outcome.reason,
                    "profit": outcome.profit,
                    "exit_time": outcome.exit_time,
                }
            )
            logger.info(
                "Forward paper trade %s -> %s (%s) profit=%s",
                decision.event_key,
                outcome.status,
                outcome.reason,
                outcome.profit,
            )
    logger.info("Forward resolution complete: resolved=%d awaiting=%d", len(resolved), awaiting)
    if json_report:
        print(json.dumps({"resolved": resolved, "awaiting": awaiting}, indent=2, default=str))
    return 0


def run_forward_summary(settings: Settings, *, json_report: bool = False) -> int:
    from forward.evidence import ForwardLedger
    from storage.database import configure_database, session_factory

    configure_database(settings)
    summary = ForwardLedger(session_factory(), settings.mt5.symbol).summary()
    logger.info(
        "Forward paper summary: closed=%d pending=%d cancelled=%d net=%.2f expectancy=%.2f "
        "max_dd=%.2f span_days=%d evidence_sufficient=%s",
        summary.closed,
        summary.pending,
        summary.cancelled,
        summary.net_profit,
        summary.expectancy,
        summary.maximum_drawdown,
        summary.span_days,
        summary.evidence_sufficient,
    )
    for note in summary.notes:
        logger.info("Forward paper note: %s", note)
    if json_report:
        print(json.dumps(summary.to_dict(), indent=2))
    return 0


def monitor_once(settings: Settings, *, reset_emergency_stop: bool = False) -> int:
    from sqlalchemy.exc import SQLAlchemyError

    from monitoring.health_monitor import run_monitor_once

    try:
        report = run_monitor_once(settings, reset_stop=reset_emergency_stop)
    except SQLAlchemyError as error:
        logger.error("Monitoring failed to access persistent state: %s", error)
        return 1
    if not report.healthy:
        logger.error("Monitoring reported one or more health alerts")
        return 1
    if report.emergency_stop.active:
        logger.error(
            "Emergency stop remains active: %s", report.emergency_stop.reason
        )
        return 1
    logger.info(
        "Monitoring completed: all checks healthy; emergency stop is clear"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="GOLDEN EYE AI")
    parser.add_argument("--check-mt5", action="store_true", help="Run read-only MT5 diagnostic")
    parser.add_argument(
        "--generate-dashboard-credentials",
        action="store_true",
        help="Generate a PBKDF2 password hash and session secret for the local dashboard",
    )
    parser.add_argument(
        "--reconcile-executions",
        action="store_true",
        help="Reconcile in-flight order dispatches and verify protective SL/TP",
    )
    parser.add_argument(
        "--sync-market-data",
        action="store_true",
        help="Sync XAUUSD candles into local SQLite and report data health",
    )
    parser.add_argument(
        "--analyse",
        action="store_true",
        help="Sync data and print a deterministic market-intelligence summary",
    )
    parser.add_argument(
        "--strategy",
        action="store_true",
        help="Evaluate the market report and print scored trade proposals without orders",
    )
    parser.add_argument(
        "--risk",
        action="store_true",
        help="Evaluate proposals through the risk engine without placing orders",
    )
    parser.add_argument(
        "--execute-dry-run",
        action="store_true",
        help="Validate risk-approved orders and show what would be sent without placing orders",
    )
    parser.add_argument(
        "--journal-summary",
        action="store_true",
        help="Show local decision journal counts and closed-trade performance",
    )
    parser.add_argument(
        "--sync-trade-history",
        action="store_true",
        help="Import closed-trade outcomes from MT5 history, then show journal metrics",
    )
    parser.add_argument(
        "--backtest",
        action="store_true",
        help="Run strategy/risk simulation on stored historical candles without orders",
    )
    parser.add_argument(
        "--backtest-bars",
        type=int,
        default=100,
        help="Maximum recent H1 decision bars to evaluate (default: 100)",
    )
    parser.add_argument(
        "--backtest-m5-bars",
        type=int,
        default=12_550,
        help="M5 history depth for the backtest (100..50000; default 12550)",
    )
    parser.add_argument(
        "--walk-forward",
        action="store_true",
        help="Run purged expanding walk-forward validation folds with the backtest",
    )
    parser.add_argument(
        "--backtest-json",
        action="store_true",
        help="Print the complete performance breakdown as JSON",
    )
    parser.add_argument(
        "--require-validation-pass",
        action="store_true",
        help="Return exit code 1 when the Stage 9 validation gate fails",
    )
    parser.add_argument(
        "--robustness",
        action="store_true",
        help="Run cost-shock and split-boundary stress tests using cached deterministic analysis",
    )
    parser.add_argument(
        "--robustness-json",
        action="store_true",
        help="Print the complete robustness matrix as JSON",
    )
    parser.add_argument(
        "--advisory",
        action="store_true",
        help="Generate deterministic read-only market/risk interpretation from verified data",
    )
    parser.add_argument(
        "--advisory-validation",
        action="store_true",
        help="Generate deterministic interpretation of Stage 9 validation and robustness results",
    )
    parser.add_argument(
        "--advisory-json",
        action="store_true",
        help="Print advisory notes as JSON",
    )
    parser.add_argument(
        "--forward-record",
        action="store_true",
        help="Record one read-only paper decision at the latest H1 close (no orders)",
    )
    parser.add_argument(
        "--forward-resolve",
        action="store_true",
        help="Resolve pending paper decisions using subsequent M5 bars and realistic costs",
    )
    parser.add_argument(
        "--forward-summary",
        action="store_true",
        help="Report accumulated forward paper evidence and sufficiency gate",
    )
    parser.add_argument(
        "--forward-json",
        action="store_true",
        help="Print forward paper records or summary as JSON",
    )
    parser.add_argument(
        "--monitor-once",
        action="store_true",
        help="Check database, MT5, candle health and open-position protection",
    )
    parser.add_argument(
        "--clear-emergency-stop",
        action="store_true",
        help="Clear the persistent stop only if all monitoring checks are healthy",
    )
    arguments = parser.parse_args()

    settings = load_settings()
    configure_logging(settings.core.log_level)
    logger.info("GOLDEN EYE AI started")
    report_mode(settings)

    if arguments.risk:
        return evaluate_risk(settings)
    if arguments.strategy:
        return evaluate_strategy(settings)
    if arguments.execute_dry_run:
        return execute_dry_run(settings)
    if arguments.journal_summary:
        return report_journal(settings)
    if arguments.sync_trade_history:
        return sync_trade_history(settings)
    if arguments.backtest:
        return run_backtest(
            settings,
            arguments.backtest_bars,
            require_pass=arguments.require_validation_pass,
            m5_bars=arguments.backtest_m5_bars,
            with_walk_forward=arguments.walk_forward,
            json_report=arguments.backtest_json,
        )
    if arguments.robustness:
        return run_robustness_check(
            settings,
            arguments.backtest_bars,
            m5_bars=arguments.backtest_m5_bars,
            json_report=arguments.robustness_json,
        )
    if arguments.advisory_validation:
        return run_advisory_validation(
            settings,
            max_decisions=arguments.backtest_bars,
            m5_bars=arguments.backtest_m5_bars,
            json_report=arguments.advisory_json,
        )
    if arguments.advisory:
        return run_advisory(settings, json_report=arguments.advisory_json)
    if arguments.forward_record:
        return run_forward_record(settings, json_report=arguments.forward_json)
    if arguments.forward_resolve:
        return run_forward_resolve(settings, json_report=arguments.forward_json)
    if arguments.forward_summary:
        return run_forward_summary(settings, json_report=arguments.forward_json)
    if arguments.clear_emergency_stop:
        return monitor_once(settings, reset_emergency_stop=True)
    if arguments.monitor_once:
        return monitor_once(settings)
    if arguments.analyse:
        return analyse_market(settings)
    if arguments.sync_market_data:
        return sync_market_data(settings)
    if arguments.generate_dashboard_credentials:
        from getpass import getpass

        from backend.api.auth import generate_secret_key, hash_password

        password = getpass("Dashboard password: ")
        if len(password) < 12:
            logger.error("Dashboard password must be at least 12 characters")
            return 1
        print("DASHBOARD_PASSWORD_HASH=" + hash_password(password))
        print("DASHBOARD_SECRET_KEY=" + generate_secret_key())
        return 0
    if arguments.reconcile_executions:
        from execution.reconciliation import reconcile_executions

        report = reconcile_executions(settings, halt_on_unreconciled=True)
        logger.info(
            "Reconciliation: pending=%s protected=%s unprotected=%s closed=%s unreconciled=%s alerts=%s",
            report.pending_dispatches,
            report.reconciled_protected,
            report.reconciled_unprotected,
            report.reconciled_closed,
            report.unreconciled_blocked,
            ", ".join(report.alerts) or "none",
        )
        return 0 if report.unreconciled_blocked == 0 and not report.unprotected_positions else 1
    if arguments.check_mt5:
        return check_mt5(settings)

    if not settings.orders_permitted:
        logger.info("Analysis-only mode: no orders can be placed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
