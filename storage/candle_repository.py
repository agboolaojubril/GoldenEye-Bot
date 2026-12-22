from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from connection.market_data import Candle
from storage.database import session_scope
from storage.models import CandleRow, SyncStateRow


class CandleRepository:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory

    def upsert(self, symbol: str, timeframe: str, candles: tuple[Candle, ...]) -> int:
        with session_scope(self.factory) as session:
            existing = set(
                session.scalars(
                    select(CandleRow.time).where(
                        CandleRow.symbol == symbol, CandleRow.timeframe == timeframe
                    )
                ).all()
            )
            new_rows = [
                CandleRow(
                    symbol=symbol,
                    timeframe=timeframe,
                    time=candle.time,
                    open=candle.open,
                    high=candle.high,
                    low=candle.low,
                    close=candle.close,
                    tick_volume=candle.tick_volume,
                    spread_points=candle.spread_points,
                    real_volume=candle.real_volume,
                )
                for candle in candles
                if candle.time not in existing
            ]
            session.add_all(new_rows)
        return len(new_rows)

    def load(self, symbol: str, timeframe: str, limit: int = 500) -> tuple[Candle, ...]:
        with session_scope(self.factory) as session:
            rows = session.scalars(
                select(CandleRow)
                .where(CandleRow.symbol == symbol, CandleRow.timeframe == timeframe)
                .order_by(CandleRow.time.desc())
                .limit(limit)
            ).all()
        return tuple(
            Candle(
                time=row.time,
                open=row.open,
                high=row.high,
                low=row.low,
                close=row.close,
                tick_volume=row.tick_volume,
                spread_points=row.spread_points,
                real_volume=row.real_volume,
            )
            for row in reversed(rows)
        )

    def count(self, symbol: str, timeframe: str) -> int:
        with session_scope(self.factory) as session:
            value = session.scalar(
                select(func.count(CandleRow.id)).where(
                    CandleRow.symbol == symbol, CandleRow.timeframe == timeframe
                )
            )
        return int(value or 0)

    def latest_time(self, symbol: str, timeframe: str) -> int | None:
        with session_scope(self.factory) as session:
            return session.scalar(
                select(func.max(CandleRow.time)).where(
                    CandleRow.symbol == symbol, CandleRow.timeframe == timeframe
                )
            )

    def set_sync_state(
        self,
        symbol: str,
        timeframe: str,
        last_candle_time: int,
        last_sync_server_time: int,
        synced_rows: int,
    ) -> None:
        with session_scope(self.factory) as session:
            session.merge(
                SyncStateRow(
                    symbol=symbol,
                    timeframe=timeframe,
                    last_candle_time=last_candle_time,
                    last_sync_server_time=last_sync_server_time,
                    synced_rows=synced_rows,
                )
            )

    def get_sync_state(self, symbol: str, timeframe: str) -> SyncStateRow | None:
        with session_scope(self.factory) as session:
            return session.get(SyncStateRow, (symbol, timeframe))
