from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ai.advisor import AdvisoryEngine
from ai.external_advisor import build_ai_payload
from analytics.performance import summarize_performance
from config.risk_limits import DEFAULT_RISK_LIMITS
from config.settings import PROJECT_ROOT, Settings
from config.strategy_config import DEFAULT_STRATEGY_CONFIG, TIMEFRAMES
from connection.account_manager import AccountManager
from connection.market_data import MarketData
from connection.market_data_engine import MarketDataEngine
from connection.mt5_connector import MT5Connector
from execution.execution_engine import ExecutionContext, ExecutionEngine
from execution.position_manager import PositionManager
from forward.evidence import ForwardLedger
from intelligence.analyser import IntelligenceAnalyser
from intelligence.fair_value_gaps import unmitigated_fvgs
from intelligence.session_behaviour import session_for_time
from monitoring.emergency_stop import EmergencyStopStore
from news.calendar import build_calendar_provider
from news.gate import NewsDecision, NewsGate
from risk.models import ApprovedTrade, RiskContext
from risk.risk_engine import RiskEngine
from risk.streaks import daily_consecutive_losses
from storage.database import session_factory
from storage.trade_history_sync import sync_closed_trade_history
from storage.trade_journal import JournalEvent, TradeJournal
from strategy.models import SetupProposal
from intelligence.models import Direction, TrendDirection
from strategy.strategy_engine import StrategyContext, StrategyEngine

_MT5_ACCESS_LOCK = threading.Lock()


def _news_decision(settings: Settings, now: int) -> NewsDecision:
    staleness = getattr(settings.news, "max_staleness_seconds", 3600)
    from config.news_config import NewsConfig

    config = NewsConfig(max_calendar_staleness_seconds=staleness)
    provider = build_calendar_provider(settings)
    return NewsGate(config).evaluate(provider.snapshot(now, config), now)


def _reconciliation_payload(journal: TradeJournal) -> dict[str, Any]:
    dispatches = journal.events(event_type="order_dispatch", limit=10_000)
    pending = [
        event.event_key.removeprefix("order-dispatch:")
        for event in dispatches
        if event.status == "dispatching"
        and journal.event_by_key(f"order-result:{event.event_key.removeprefix('order-dispatch:')}") is None
    ]
    alerts = journal.events(event_type="protection_alert", limit=20)
    return {
        "pending_dispatches": len(pending),
        "pending_keys": pending,
        "protection_alerts": [event.details for event in alerts if event.details],
    }


def _news_payload(decision: NewsDecision) -> dict[str, Any]:
    return {
        "allow_new_entries": decision.allow_new_entries,
        "reasons": list(decision.reasons),
        "blocking_events": [
            {
                "event_id": event.event_id,
                "time": event.time,
                "currency": event.currency,
                "impact": event.impact,
                "title": event.title,
                "source": event.source,
            }
            for event in decision.blocking_events
        ],
        "calendar_available": bool(decision.snapshot and decision.snapshot.available),
        "calendar_reliable": bool(decision.snapshot and decision.snapshot.reliable),
        "fetched_at": decision.snapshot.fetched_at if decision.snapshot else 0,
    }


def dashboard_snapshot(settings: Settings) -> dict[str, Any]:
    with _MT5_ACCESS_LOCK:
        return _build_dashboard_snapshot(settings)


def _build_dashboard_snapshot(settings: Settings) -> dict[str, Any]:
    factory = session_factory()
    emergency_stop = EmergencyStopStore(factory)
    journal = TradeJournal(factory)
    symbol = settings.mt5.symbol

    with MT5Connector(settings.mt5) as connector:
        market_data = MarketData(connector)
        data_engine = MarketDataEngine(
            connector,
            market_data,
            factory=factory,
            holidays=settings.broker_holiday_dates,
            break_hours=settings.daily_break_hours,
            early_close_dates=settings.early_close_day_dates,
        )
        data_engine.sync_all(symbol, count=100)
        account_manager = AccountManager(connector)
        account = account_manager.snapshot()
        spec = account_manager.symbol_spec(symbol)
        tick = market_data.fresh_tick(symbol, max_age_seconds=60)
        chart_candles = data_engine.stored_candles(symbol, "M5", limit=100)
        analyser = IntelligenceAnalyser(data_engine, symbol)
        report = analyser.analyse()
        positions = PositionManager(connector).positions()
        now = tick.time
        account_data = {
            "balance": account.balance,
            "equity": account.equity,
            "floating_pnl": account.profit,
            "currency": account.currency,
            "mode": account.mode_label,
            "server": account.server,
            "login_masked": _mask_login(account.login),
        }
        market_data_payload = {
            "symbol": symbol,
            "price": tick.mid,
            "bid": tick.bid,
            "ask": tick.ask,
            "spread_points": round(tick.spread_price / spec.point),
            "spread_price": tick.spread_price,
            "direction": report.timeframes["H1"].trend.direction.value,
            "session": session_for_time(now).value,
            "as_of": now,
        }
        position_payload = [
            {
                "ticket": item.ticket,
                "symbol": item.symbol,
                "direction": item.direction.value,
                "volume": item.volume,
                "entry": item.price_open,
                "stop_loss": item.stop_loss,
                "take_profit": item.take_profit,
                "floating_pnl": item.profit,
                "protected": item.has_stop_loss and item.has_take_profit,
            }
            for item in positions
        ]

    closed_events = journal.events(event_type="trade_closed", limit=10_000)
    performance = summarize_performance(journal)
    now_utc = datetime.fromtimestamp(now, tz=timezone.utc)
    day_pnl = sum(
        event.profit or 0
        for event in closed_events
        if datetime.fromtimestamp(event.event_time, tz=timezone.utc).date()
        == now_utc.date()
    )
    week_start = now_utc.date().fromordinal(
        now_utc.date().toordinal() - now_utc.isoweekday() + 1
    )
    week_pnl = sum(
        event.profit or 0
        for event in closed_events
        if datetime.fromtimestamp(event.event_time, tz=timezone.utc).date()
        >= week_start
    )
    trades_today = sum(
        1
        for event in closed_events
        if datetime.fromtimestamp(event.event_time, tz=timezone.utc).date()
        == now_utc.date()
    )
    consecutive_losses = daily_consecutive_losses(
        (
            (
                datetime.fromtimestamp(event.event_time, tz=timezone.utc).date(),
                event.profit or 0,
            )
            for event in closed_events
        ),
        now_utc.date(),
    )
    news_decision = _news_decision(settings, now)
    risk_context = RiskContext(
        balance=account_data["balance"],
        equity=account_data["equity"],
        open_positions=len(position_payload),
        trades_today=trades_today,
        realized_pnl_today=day_pnl,
        realized_pnl_week=week_pnl,
        consecutive_losses=consecutive_losses,
        spread_points=market_data_payload["spread_points"],
        emergency_stop=emergency_stop.is_active(),
        news_block_reasons=news_decision.reasons,
    )
    strategy_context = StrategyContext(
        price=market_data_payload["price"],
        spread_points=market_data_payload["spread_points"],
        server_time=now,
        session=session_for_time(now),
    )
    strategy_result = StrategyEngine(DEFAULT_STRATEGY_CONFIG).evaluate(
        report, strategy_context
    )
    signals: list[dict[str, Any]] = []
    risk_approvals: list[Any] = []
    risk_rejections: list[Any] = []
    for proposal in strategy_result.proposals:
        risk = RiskEngine().evaluate(proposal, risk_context, spec)
        risk_approvals.extend(risk.approved)
        risk_rejections.extend(risk.rejected)
        approval_key = f"approval:{proposal.symbol}:{proposal.direction.value}:{proposal.setup_time}:{int(round(proposal.entry, 2)*100)}:{int(round(proposal.stop_loss, 2)*100)}:{int(round(proposal.take_profit, 2)*100)}"
        if risk.approved:
            approved = risk.approved[0]
            journal.record(
                JournalEvent(
                    event_key=approval_key,
                    event_type="approval_request",
                    event_time=int(time.time()),
                    symbol=proposal.symbol,
                    direction=proposal.direction.value,
                    status="pending_approval",
                    score=proposal.score,
                    volume=approved.lot_size,
                    entry=proposal.entry,
                    stop_loss=proposal.stop_loss,
                    take_profit=proposal.take_profit,
                    risk_amount=approved.risk_amount,
                    details={
                        "confirmations": list(proposal.confirmations),
                        "risk_reward": proposal.risk_reward,
                        "spread_points": market_data_payload["spread_points"],
                        "session": proposal.session,
                        "setup_time": proposal.setup_time,
                        "icc_phase": proposal.icc_phase,
                        "amd_phase": proposal.amd_phase,
                        "entry_model": proposal.entry_model,
                        "human_approval_required": True,
                    },
                )
            )
        signals.append(
            {
                "symbol": proposal.symbol,
                "direction": proposal.direction.value,
                "score": proposal.score,
                "entry": proposal.entry,
                "stop_loss": proposal.stop_loss,
                "take_profit": proposal.take_profit,
                "risk_reward": proposal.risk_reward,
                "session": proposal.session,
                "confirmations": list(proposal.confirmations),
                "risk_status": "approved" if risk.approved else "rejected",
                "risk_reasons": [
                    reason for rejection in risk.rejected for reason in rejection.reasons
                ],
                "lot_size": risk.approved[0].lot_size if risk.approved else None,
                "approval_key": approval_key if risk.approved else None,
                "icc_phase": proposal.icc_phase,
                "amd_phase": proposal.amd_phase,
                "entry_model": proposal.entry_model,
            }
        )

    recent_events = journal.events(limit=30)
    logs = _recent_logs(_log_file())
    stop_state = emergency_stop.state()
    timeframe_rows = []
    for timeframe in TIMEFRAMES:
        item = report.timeframes[timeframe]
        health = analyser.health_reports[timeframe]
        timeframe_rows.append(
            {
                "timeframe": timeframe,
                "direction": item.trend.direction.value,
                "latest_close": item.candles[-1].close if item.candles else None,
                "atr": item.volatility.latest_atr,
                "volatility": item.volatility.regime.value,
                "structure_events": len(item.structure),
                "sweeps": len(item.sweeps),
                "open_fvgs": len(unmitigated_fvgs(item.fair_value_gaps)),
                "health": "reliable" if health.reliable else "unreliable",
                "candle_count": health.candle_count,
                "missing_candles": health.missing_candle_count,
            }
        )

    closed_history = [
        _event_payload(event)
        for event in journal.events(event_type="trade_closed", limit=50)
    ]
    advisory = AdvisoryEngine().interpret_market(
        symbol=symbol,
        report=report,
        strategy_result=strategy_result,
        risk_approvals=tuple(risk_approvals),
        risk_rejections=tuple(risk_rejections),
        health_ok=all(item.reliable for item in analyser.health_reports.values()),
        emergency_stop_active=emergency_stop.is_active(),
        spread_points=market_data_payload["spread_points"],
        generated_at=int(time.time()),
    )
    ai_result = build_ai_payload(settings.ai, advisory)
    forward_summary = ForwardLedger(factory, symbol).summary().to_dict()
    pending_approvals = [_event_payload(item) for item in journal.pending_approval_requests(symbol=symbol, limit=50)]
    return {
        "generated_at": int(time.time()),
        "account": account_data,
        "market": market_data_payload,
        "chart": {
            "timeframe": "M5",
            "candles": [
                {
                    "time": item.time,
                    "open": item.open,
                    "high": item.high,
                    "low": item.low,
                    "close": item.close,
                    "spread_points": item.spread_points,
                }
                for item in chart_candles
            ],
        },
        "intelligence": {
            "higher_timeframe_levels": len(report.higher_timeframe_levels),
            "timeframes": timeframe_rows,
        },
        "signals": signals,
        "news": _news_payload(news_decision),
        "reconciliation": _reconciliation_payload(journal),
        "strategy_rejections": [
            {
                "direction": item.direction.value,
                "score": item.score,
                "reasons": list(item.reasons),
                "created_at": item.created_at,
            }
            for item in strategy_result.rejected
        ],
        "pending_approvals": pending_approvals,
        "positions": position_payload,
        "history": closed_history,
        "journal": [_event_payload(event) for event in recent_events],
        "performance": {
            "closed_trades": performance.closed_trades,
            "wins": performance.wins,
            "losses": performance.losses,
            "breakeven": performance.breakeven,
            "realized_pnl": performance.net_profit,
            "win_rate": performance.win_rate,
            "profit_factor": performance.profit_factor,
            "maximum_drawdown": performance.maximum_drawdown,
            "history_source": "SQLite trade journal; import MT5 history to refresh",
        },
        "risk": {
            "daily_realized_pnl": day_pnl,
            "weekly_realized_pnl": week_pnl,
            "daily_limit": account_data["balance"] * DEFAULT_RISK_LIMITS.max_daily_loss,
            "weekly_limit": account_data["balance"] * DEFAULT_RISK_LIMITS.max_weekly_loss,
            "daily_usage": max(0.0, -day_pnl)
            / max(account_data["balance"] * DEFAULT_RISK_LIMITS.max_daily_loss, 1e-9),
            "weekly_usage": max(0.0, -week_pnl)
            / max(account_data["balance"] * DEFAULT_RISK_LIMITS.max_weekly_loss, 1e-9),
            "risk_per_trade": DEFAULT_RISK_LIMITS.risk_per_trade,
            "max_positions": DEFAULT_RISK_LIMITS.max_positions,
            "open_positions": len(position_payload),
            "max_trades_per_day": DEFAULT_RISK_LIMITS.max_trades_per_day,
            "trades_today": trades_today,
            "consecutive_losses": consecutive_losses,
        },
        "ai": {
            "provider": ai_result.provider,
            "configured_provider": ai_result.configured_provider,
            "available": ai_result.available,
            "message": ai_result.message,
            "advisory": ai_result.advisory,
        },
        "forward": forward_summary,
        "connection": {
            "connected": True,
            "server": account.server,
            "mode": account.mode_label,
            "login_masked": account_data["login_masked"],
            "orders_permitted": settings.orders_permitted,
            "operating_mode": settings.effective_mode.value,
            "requested_mode": settings.core.trading_mode.value,
            "mode_blockers": list(settings.mode_blockers),
        },
        "logs": logs,
        "settings": {
            "symbol": symbol,
            "trading_mode": settings.effective_mode.value,
            "requested_mode": settings.core.trading_mode.value,
            "risk_per_trade": DEFAULT_RISK_LIMITS.risk_per_trade,
            "max_daily_loss": DEFAULT_RISK_LIMITS.max_daily_loss,
            "max_weekly_loss": DEFAULT_RISK_LIMITS.max_weekly_loss,
            "max_spread_points": DEFAULT_RISK_LIMITS.max_spread_points,
            "allowed_sessions": list(DEFAULT_STRATEGY_CONFIG.allowed_sessions),
            "ai_provider": settings.ai.provider,
        },
        "emergency_stop": {
            "active": stop_state.active,
            "reason": stop_state.reason,
            "updated_at": stop_state.updated_at,
        },
    }


def sync_history(settings: Settings) -> dict[str, int]:
    factory = session_factory()
    journal = TradeJournal(factory)
    with _MT5_ACCESS_LOCK:
        with MT5Connector(settings.mt5) as connector:
            inserted = sync_closed_trade_history(
                connector, journal, symbol=settings.mt5.symbol
            )
    return {"imported": inserted, "closed_trades": journal.count("trade_closed")}


def resolve_approval(
    settings: Settings,
    approval_key: str,
    decision: str,
    reason: str = "",
) -> dict[str, Any]:
    if decision not in {"approved", "rejected"}:
        raise ValueError("decision must be 'approved' or 'rejected'")
    journal = TradeJournal(session_factory())
    request = journal.event_by_key(approval_key)
    if request is None or request.event_type != "approval_request":
        raise KeyError("approval request not found")
    resolution_key = f"approval-resolution:{approval_key}"
    existing = journal.event_by_key(resolution_key)
    if existing is not None:
        return {"ok": True, "approval_key": approval_key, "decision": existing.status, "already_resolved": True}
    status = "approved_by_human" if decision == "approved" else "rejected_by_human"
    journal.record(
        JournalEvent(
            event_key=resolution_key,
            event_type="approval_resolution",
            event_time=int(time.time()),
            symbol=request.symbol,
            direction=request.direction,
            status=status,
            score=request.score,
            volume=request.volume,
            entry=request.entry,
            stop_loss=request.stop_loss,
            take_profit=request.take_profit,
            risk_amount=request.risk_amount,
            details={
                "approval_key": approval_key,
                "decision": decision,
                "reason": reason,
                "human_approval": True,
                "orders_sent": False,
            },
        )
    )
    return {"ok": True, "approval_key": approval_key, "decision": status, "already_resolved": False}


def execute_approved_order(settings: Settings, approval_key: str) -> dict[str, Any]:
    from config.settings import TradingMode

    if settings.effective_mode is not TradingMode.HUMAN_APPROVED_DEMO:
        raise PermissionError("orders require HUMAN_APPROVED_DEMO effective mode")
    if not settings.core.demo_authorized:
        raise PermissionError("DEMO_AUTHORIZED must be enabled")
    factory = session_factory()
    journal = TradeJournal(factory)
    request = journal.event_by_key(approval_key)
    resolution = journal.event_by_key(f"approval-resolution:{approval_key}")
    if request is None or request.event_type != "approval_request":
        raise KeyError("approval request not found")
    if resolution is None or resolution.status != "approved_by_human":
        raise PermissionError("human approval is required before execution")
    execution_key = f"approval-execution:{approval_key}"
    if journal.event_by_key(execution_key) is not None:
        return {"ok": True, "approval_key": approval_key, "already_executed": True, "sent": False}

    symbol = settings.mt5.symbol
    with _MT5_ACCESS_LOCK:
        with MT5Connector(settings.mt5) as connector:
            account_manager = AccountManager(connector)
            account = account_manager.snapshot()
            if not account.is_demo:
                raise PermissionError("only a verified demo account may be used")
            spec = account_manager.require_tradeable_symbol(symbol)
            market_data = MarketData(connector)
            tick = market_data.fresh_tick(symbol, max_age_seconds=60)
            positions = PositionManager(connector).positions()
            spread_points = round(tick.spread_price / spec.point)
            now = tick.time
            emergency_stop = EmergencyStopStore(factory)
            if emergency_stop.is_active():
                raise PermissionError("emergency stop is active")

            closed_events = journal.events(event_type="trade_closed", limit=10_000)
            now_utc = datetime.fromtimestamp(now, tz=timezone.utc)
            day_pnl = sum(
                event.profit or 0
                for event in closed_events
                if datetime.fromtimestamp(event.event_time, tz=timezone.utc).date() == now_utc.date()
            )
            week_start = now_utc.date().fromordinal(
                now_utc.date().toordinal() - now_utc.isoweekday() + 1
            )
            week_pnl = sum(
                event.profit or 0
                for event in closed_events
                if datetime.fromtimestamp(event.event_time, tz=timezone.utc).date() >= week_start
            )
            trades_today = sum(
                1
                for event in closed_events
                if datetime.fromtimestamp(event.event_time, tz=timezone.utc).date() == now_utc.date()
            )
            consecutive_losses = daily_consecutive_losses(
                (
                    (
                        datetime.fromtimestamp(event.event_time, tz=timezone.utc).date(),
                        event.profit or 0,
                    )
                    for event in closed_events
                ),
                now_utc.date(),
            )
            risk_context = RiskContext(
                balance=account.balance,
                equity=account.equity,
                open_positions=len(positions),
                trades_today=trades_today,
                realized_pnl_today=day_pnl,
                realized_pnl_week=week_pnl,
                consecutive_losses=consecutive_losses,
                spread_points=spread_points,
                emergency_stop=emergency_stop.is_active(),
                news_block_reasons=_news_decision(settings, now).reasons,
            )
            direction = Direction.BULLISH if request.direction == "BULLISH" else Direction.BEARISH
            proposal = SetupProposal(
                symbol=request.symbol,
                direction=direction,
                score=int(request.score or 0),
                confirmations=tuple((request.details or {}).get("confirmations", ())),
                higher_timeframe_bias=TrendDirection.BULLISH if direction is Direction.BULLISH else TrendDirection.BEARISH,
                setup_timeframe="H1",
                entry_timeframe="M5",
                entry=float(request.entry or 0),
                stop_loss=float(request.stop_loss or 0),
                take_profit=float(request.take_profit or 0),
                risk_reward=float((request.details or {}).get("risk_reward", 0)),
                stop_basis="approved_setup",
                target_basis="approved_setup",
                setup_time=int((request.details or {}).get("setup_time", 0)),
                market_structure="approved_setup",
                liquidity_conditions="approved_setup",
                fvg_info="approved_setup",
                session=str((request.details or {}).get("session", "")),
                spread_points=int((request.details or {}).get("spread_points", spread_points)),
                volatility_regime="NORMAL",
            )
            risk = RiskEngine().evaluate(proposal, risk_context, spec)
            approved_trades = risk.approved
            if not approved_trades:
                reasons = [reason for item in risk.rejected for reason in item.reasons]
                journal.record(
                    JournalEvent(
                        event_key=execution_key,
                        event_type="execution",
                        event_time=int(time.time()),
                        symbol=request.symbol,
                        direction=request.direction,
                        status="vetoed_on_revalidation",
                        score=request.score,
                        volume=request.volume,
                        entry=request.entry,
                        stop_loss=request.stop_loss,
                        take_profit=request.take_profit,
                        details={"approval_key": approval_key, "reasons": reasons, "orders_sent": False},
                    )
                )
                return {"ok": True, "approval_key": approval_key, "sent": False, "reasons": reasons}

            trade = approved_trades[0]
            from execution.models import OrderRequest

            order = OrderRequest(
                symbol=trade.proposal.symbol,
                direction=trade.proposal.direction,
                lot_size=trade.lot_size,
                entry=trade.proposal.entry,
                stop_loss=trade.proposal.stop_loss,
                take_profit=trade.proposal.take_profit,
                comment=f"GE:{approval_key[:12]}",
            )
            executor = ExecutionEngine(connector, settings, emergency_stop, journal)
            decision = executor.execute_request(
                order,
                spec,
                ExecutionContext(dry_run=False, market_open=True, emergency_stop=False),
                idempotency_key=approval_key,
            )
            protected = False
            if decision.sent:
                tracked = executor.open_positions(symbol)
                protected = any(
                    item.ticket == decision.order_ticket and item.has_stop_loss and item.has_take_profit
                    for item in tracked
                )
            status = "sent_unprotected" if decision.sent and not protected else ("sent" if decision.sent else "not_sent")
            journal.record(
                JournalEvent(
                    event_key=execution_key,
                    event_type="execution",
                    event_time=int(time.time()),
                    symbol=order.symbol,
                    direction=order.direction.value,
                    status=status,
                    ticket=decision.order_ticket,
                    volume=order.lot_size,
                    entry=decision.validation.normalized_entry,
                    stop_loss=decision.validation.normalized_stop_loss,
                    take_profit=decision.validation.normalized_take_profit,
                    risk_amount=trade.risk_amount,
                    details={
                        "approval_key": approval_key,
                        "dry_run": decision.dry_run,
                        "retcode": decision.retcode,
                        "comment": decision.comment,
                        "deal_ticket": decision.deal_ticket,
                        "filled_price": decision.filled_price,
                        "slippage_points": decision.slippage_points,
                        "idempotency_key": approval_key,
                        "reasons": list(decision.reasons),
                        "protective_orders_verified": protected,
                        "orders_sent": decision.sent,
                    },
                )
            )
            if decision.sent and not protected:
                logger.error("Order sent without verified protective SL/TP: ticket=%s", decision.order_ticket)
            return {
                "ok": True,
                "approval_key": approval_key,
                "sent": decision.sent,
                "ticket": decision.order_ticket,
                "retcode": decision.retcode,
                "protective_orders_verified": protected,
                "reasons": list(decision.reasons),
            }


def activate_emergency_stop(settings: Settings, reason: str) -> dict[str, Any]:
    factory = session_factory()
    state = EmergencyStopStore(factory).activate(reason)
    return {
        "active": state.active,
        "reason": state.reason,
        "updated_at": state.updated_at,
    }


def _event_payload(event: JournalEvent) -> dict[str, Any]:
    return {
        "event_key": event.event_key,
        "event_type": event.event_type,
        "event_time": event.event_time,
        "symbol": event.symbol,
        "direction": event.direction,
        "status": event.status,
        "ticket": event.ticket,
        "score": event.score,
        "volume": event.volume,
        "entry": event.entry,
        "stop_loss": event.stop_loss,
        "take_profit": event.take_profit,
        "risk_amount": event.risk_amount,
        "profit": event.profit,
        "details": event.details or {},
    }


def _mask_login(login: int) -> str:
    value = str(login)
    return f"••••{value[-4:]}" if len(value) > 4 else "••••"


def _log_file() -> Path:
    from config.logging_config import LOG_FILE

    return LOG_FILE


def _recent_logs(path: Path, limit: int = 80) -> list[str]:
    if not path.is_file():
        return []
    with path.open("r", encoding="utf-8", errors="replace") as stream:
        return [_redact_account_ids(line.rstrip()) for line in stream.readlines()[-limit:]]


def _redact_account_ids(line: str) -> str:
    line = re.sub(
        r"(?i)(login\s*=\s*)(\d+)",
        lambda match: f"{match.group(1)}{_mask_login(int(match.group(2)))}",
        line,
    )
    return re.sub(
        r"(?i)(\baccount\s+)(\d{4,})",
        lambda match: f"{match.group(1)}{_mask_login(int(match.group(2)))}",
        line,
    )
