from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import MetaTrader5 as mt5

from config.settings import Settings
from connection.mt5_connector import MT5Connector
from monitoring.emergency_stop import EmergencyStopStore
from storage.database import session_factory
from storage.trade_journal import JournalEvent, TradeJournal

MAGIC = 810081


@dataclass(frozen=True)
class ReconciliationReport:
    pending_dispatches: int
    reconciled_protected: int
    reconciled_unprotected: int
    reconciled_closed: int
    unreconciled_blocked: int
    unprotected_positions: tuple[int, ...]
    emergency_stop_activated: bool
    alerts: tuple[str, ...] = field(default_factory=tuple)


def reconcile_executions(
    settings: Settings,
    *,
    stale_after_seconds: int = 300,
    halt_on_unreconciled: bool = False,
    connector: MT5Connector | None = None,
    journal: TradeJournal | None = None,
) -> ReconciliationReport:
    factory = session_factory()
    journal = journal or TradeJournal(factory)
    stop_store = EmergencyStopStore(factory)
    dispatches = tuple(
        event
        for event in journal.events(event_type="order_dispatch", limit=10_000)
        if event.status == "dispatching"
        and journal.event_by_key(f"order-result:{event.event_key.removeprefix('order-dispatch:')}") is None
    )
    alerts: list[str] = []
    reconciled_protected = 0
    reconciled_unprotected = 0
    reconciled_closed = 0
    unreconciled = 0

    def _handle(key: str, dispatch: JournalEvent, position: Any | None, deal: Any | None, now: int) -> bool:
        nonlocal reconciled_protected, reconciled_unprotected, reconciled_closed, unreconciled
        result_key = f"order-result:{key}"
        if position is not None:
            protected = float(getattr(position, "sl", 0)) > 0 and float(getattr(position, "tp", 0)) > 0
            status = "reconciled_protected" if protected else "reconciled_unprotected"
            if protected:
                reconciled_protected += 1
            else:
                reconciled_unprotected += 1
                alerts.append(f"unprotected_reconciled_position:{int(position.ticket)}")
            journal.record(
                JournalEvent(
                    event_key=result_key,
                    event_type="order_result",
                    event_time=now,
                    symbol=str(position.symbol),
                    direction=dispatch.direction,
                    status=status,
                    ticket=int(position.ticket),
                    volume=float(position.volume),
                    entry=float(position.price_open),
                    stop_loss=float(position.sl),
                    take_profit=float(position.tp),
                    details={
                        "idempotency_key": key,
                        "reconciled": True,
                        "protective_orders_verified": protected,
                        "orders_sent": True,
                    },
                )
            )
            return True
        if deal is not None:
            reconciled_closed += 1
            journal.record(
                JournalEvent(
                    event_key=result_key,
                    event_type="order_result",
                    event_time=now,
                    symbol=str(deal.symbol),
                    direction=dispatch.direction,
                    status="reconciled_closed",
                    ticket=int(getattr(deal, "order", 0)) or None,
                    volume=float(deal.volume),
                    entry=float(deal.price),
                    profit=float(deal.profit + getattr(deal, "commission", 0.0) + getattr(deal, "swap", 0.0)),
                    details={
                        "idempotency_key": key,
                        "reconciled": True,
                        "deal_ticket": int(deal.ticket),
                        "protective_orders_verified": True,
                        "orders_sent": True,
                    },
                )
            )
            return True
        if now - dispatch.event_time >= stale_after_seconds:
            unreconciled += 1
            alerts.append(f"unreconciled_dispatch:{key}")
            journal.record(
                JournalEvent(
                    event_key=result_key,
                    event_type="order_result",
                    event_time=now,
                    symbol=dispatch.symbol,
                    direction=dispatch.direction,
                    status="unreconciled_blocked",
                    details={
                        "idempotency_key": key,
                        "reconciled": False,
                        "protective_orders_verified": False,
                        "orders_sent": False,
                    },
                )
            )
            return True
        return False

    owns_connector = connector is None
    connector = connector or MT5Connector(settings.mt5)
    if owns_connector:
        connector.__enter__()
    try:
        raw_positions = tuple(mt5.positions_get(symbol=settings.mt5.symbol) or ())
        deals = _recent_deals(settings.mt5.symbol)
        now = int(time.time())
        for dispatch in dispatches:
            key = dispatch.event_key.removeprefix("order-dispatch:")
            tag = str((dispatch.details or {}).get("client_order_id", ""))
            position = next(
                (
                    item
                    for item in raw_positions
                    if tag
                    and str(getattr(item, "comment", "")) == tag
                    and int(getattr(item, "magic", 0)) == MAGIC
                ),
                None,
            )
            deal = next((item for item in deals if tag and str(item.comment) == tag), None)
            _handle(key, dispatch, position, deal, now)

        unprotected: list[int] = []
        for raw in raw_positions:
            if float(raw.sl) <= 0 or float(raw.tp) <= 0:
                unprotected.append(int(raw.ticket))
                created = journal.record(
                    JournalEvent(
                        event_key=f"protection-alert:{int(raw.ticket)}",
                        event_type="protection_alert",
                        event_time=now,
                        symbol=str(raw.symbol),
                        status="unprotected_open_position",
                        ticket=int(raw.ticket),
                        entry=float(raw.price_open),
                        stop_loss=float(raw.sl),
                        take_profit=float(raw.tp),
                        details={"protective_orders_verified": False, "orders_sent": False},
                    )
                )
                if created:
                    alerts.append(f"unprotected_open_position:{int(raw.ticket)}")
    finally:
        if owns_connector:
            connector.__exit__(None, None, None)

    stop_activated = False
    if halt_on_unreconciled and unreconciled > 0 and not stop_store.is_active():
        stop_store.activate("unreconciled_order_dispatch")
        stop_activated = True

    return ReconciliationReport(
        pending_dispatches=len(dispatches),
        reconciled_protected=reconciled_protected,
        reconciled_unprotected=reconciled_unprotected,
        reconciled_closed=reconciled_closed,
        unreconciled_blocked=unreconciled,
        unprotected_positions=tuple(unprotected),
        emergency_stop_activated=stop_activated,
        alerts=tuple(dict.fromkeys(alerts)),
    )


def _recent_deals(symbol: str) -> tuple[Any, ...]:
    try:
        end = datetime.now(tz=timezone.utc)
        start = end - timedelta(days=7)
        deals = mt5.history_deals_get(start, end)
        if deals is None:
            return ()
        return tuple(item for item in deals if str(item.symbol) == symbol and int(item.magic) == MAGIC)
    except Exception:
        return ()
