from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from storage.database import session_scope
from storage.models import TradeJournalRow


@dataclass(frozen=True)
class JournalEvent:
    event_key: str
    event_type: str
    event_time: int
    symbol: str
    direction: str = ""
    status: str = ""
    ticket: int | None = None
    score: int | None = None
    volume: float | None = None
    entry: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    risk_amount: float | None = None
    profit: float | None = None
    details: dict[str, Any] | None = None


class TradeJournal:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory

    def record(self, event: JournalEvent) -> bool:
        if not event.event_key.strip():
            raise ValueError("Journal event_key must not be empty")
        if not event.event_type.strip():
            raise ValueError("Journal event_type must not be empty")
        row = TradeJournalRow(
            event_key=event.event_key,
            event_type=event.event_type,
            event_time=event.event_time,
            symbol=event.symbol,
            direction=event.direction,
            status=event.status,
            ticket=event.ticket,
            score=event.score,
            volume=event.volume,
            entry=event.entry,
            stop_loss=event.stop_loss,
            take_profit=event.take_profit,
            risk_amount=event.risk_amount,
            profit=event.profit,
            details_json=json.dumps(event.details or {}, sort_keys=True),
        )
        with session_scope(self.factory) as session:
            existing = session.scalar(
                select(TradeJournalRow.id).where(
                    TradeJournalRow.event_key == event.event_key
                )
            )
            if existing is not None:
                return False
            session.add(row)
        return True

    def events(self, *, event_type: str | None = None, limit: int = 100) -> tuple[JournalEvent, ...]:
        if limit <= 0:
            raise ValueError("limit must be positive")
        statement = select(TradeJournalRow)
        if event_type is not None:
            statement = statement.where(TradeJournalRow.event_type == event_type)
        statement = statement.order_by(
            TradeJournalRow.event_time.desc(), TradeJournalRow.id.desc()
        ).limit(limit)
        with session_scope(self.factory) as session:
            rows = session.scalars(statement).all()
        return tuple(self._to_event(row) for row in rows)

    def closed_trade_profits(self) -> tuple[float, ...]:
        with session_scope(self.factory) as session:
            rows = session.execute(
                select(TradeJournalRow.profit)
                .where(
                    TradeJournalRow.event_type == "trade_closed",
                    TradeJournalRow.profit.is_not(None),
                )
                .order_by(TradeJournalRow.event_time, TradeJournalRow.id)
            ).scalars().all()
        return tuple(float(value) for value in rows)

    def count(self, event_type: str | None = None) -> int:
        statement = select(func.count(TradeJournalRow.id))
        if event_type is not None:
            statement = statement.where(TradeJournalRow.event_type == event_type)
        with session_scope(self.factory) as session:
            result = session.scalar(statement)
        return int(result or 0)

    @staticmethod
    def _to_event(row: TradeJournalRow) -> JournalEvent:
        details = json.loads(row.details_json)
        if not isinstance(details, dict):
            raise ValueError(f"Journal details for {row.event_key} must be a JSON object")
        return JournalEvent(
            event_key=row.event_key,
            event_type=row.event_type,
            event_time=row.event_time,
            symbol=row.symbol,
            direction=row.direction,
            status=row.status,
            ticket=row.ticket,
            score=row.score,
            volume=row.volume,
            entry=row.entry,
            stop_loss=row.stop_loss,
            take_profit=row.take_profit,
            risk_amount=row.risk_amount,
            profit=row.profit,
            details=details,
        )
