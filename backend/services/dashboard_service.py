from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ai.advisor import AdvisoryEngine
from analytics.performance import summarize_performance
from config.risk_limits import DEFAULT_RISK_LIMITS
from config.settings import PROJECT_ROOT, Settings
from config.strategy_config import DEFAULT_STRATEGY_CONFIG, TIMEFRAMES
from connection.account_manager import AccountManager
from connection.market_data import MarketData
from connection.market_data_engine import MarketDataEngine
from connection.mt5_connector import MT5Connector
from execution.position_manager import PositionManager
from forward.evidence import ForwardLedger
from intelligence.analyser import IntelligenceAnalyser
from intelligence.fair_value_gaps import unmitigated_fvgs
from intelligence.session_behaviour import session_for_time
from monitoring.emergency_stop import EmergencyStopStore
from risk.models import RiskContext
from risk.risk_engine import RiskEngine
from risk.streaks import daily_consecutive_losses
from storage.database import session_factory
from storage.trade_history_sync import sync_closed_trade_history
from storage.trade_journal import JournalEvent, TradeJournal
from strategy.strategy_engine import StrategyContext, StrategyEngine

_MT5_ACCESS_LOCK = threading.Lock()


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
            }
        )

    recent_events = journal.events(limit=30)
    logs = _recent_logs(PROJECT_ROOT / "logs" / "golden_eye.log")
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
    forward_summary = ForwardLedger(factory, symbol).summary().to_dict()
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
        "strategy_rejections": [
            {
                "direction": item.direction.value,
                "score": item.score,
                "reasons": list(item.reasons),
                "created_at": item.created_at,
            }
            for item in strategy_result.rejected
        ],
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
            "provider": "deterministic_rules",
            "configured_provider": settings.ai.provider,
            "available": True,
            "message": "Deterministic read-only advisory from verified closed-candle data; no external AI provider.",
            "advisory": advisory.to_dict(),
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
