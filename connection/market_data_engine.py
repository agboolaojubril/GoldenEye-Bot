from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, datetime, timezone

from sqlalchemy.orm import Session, sessionmaker

from config.strategy_config import TIMEFRAMES
from connection.market_data import Candle, MarketData
from connection.mt5_connector import MT5Connector
from connection.trading_sessions import (
    DEFAULT_BROKER_HOLIDAYS,
    DEFAULT_DAILY_BREAK_HOURS,
    DEFAULT_EARLY_CLOSE_DATES,
    DataQualityError,
    expected_max_age_seconds,
    is_within_trading_week,
    missing_candle_times,
)
from storage.candle_repository import CandleRepository
from storage.database import session_factory


@dataclass(frozen=True)
class SyncResult:
    symbol: str
    timeframe: str
    fetched: int
    inserted: int
    latest_candle_time: int


@dataclass(frozen=True)
class DataHealthReport:
    symbol: str
    timeframe: str
    candle_count: int
    latest_candle_time: int | None
    age_seconds: float | None
    missing_candle_count: int
    market_open: bool
    stale: bool
    reliable: bool

    @property
    def latest_server_time(self) -> datetime | None:
        if self.latest_candle_time is None:
            return None
        return datetime.fromtimestamp(self.latest_candle_time, tz=timezone.utc)


class MarketDataEngine:
    def __init__(
        self,
        connector: MT5Connector,
        market_data: MarketData,
        factory: sessionmaker[Session] | None = None,
        holidays: frozenset[date] = DEFAULT_BROKER_HOLIDAYS,
        break_hours: frozenset[int] = DEFAULT_DAILY_BREAK_HOURS,
        early_close_dates: frozenset[date] = DEFAULT_EARLY_CLOSE_DATES,
    ) -> None:
        self.connector = connector
        self.market_data = market_data
        self.repository = CandleRepository(factory or session_factory())
        self.holidays = holidays
        self.break_hours = break_hours
        self.early_close_dates = early_close_dates

    def sync(self, symbol: str, timeframe: str, count: int = 1000) -> SyncResult:
        candles = self.market_data.candles(symbol, timeframe, count=count)
        inserted = self.repository.upsert(symbol, timeframe, candles)
        server_now = int(time.time() + self.connector.server_time_offset_seconds)
        self.repository.set_sync_state(symbol, timeframe, candles[-1].time, server_now, inserted)
        return SyncResult(symbol, timeframe, len(candles), inserted, candles[-1].time)

    def sync_all(
        self, symbol: str, timeframes: tuple[str, ...] = TIMEFRAMES, count: int = 500
    ) -> dict[str, SyncResult]:
        return {timeframe: self.sync(symbol, timeframe, count) for timeframe in timeframes}

    def stored_candles(self, symbol: str, timeframe: str, limit: int = 500) -> tuple[Candle, ...]:
        return self.repository.load(symbol, timeframe, limit=limit)

    def health(self, symbol: str, timeframe: str, limit: int = 1000) -> DataHealthReport:
        candles = self.repository.load(symbol, timeframe, limit=limit)
        server_now = time.time() + self.connector.server_time_offset_seconds
        server_datetime = datetime.fromtimestamp(server_now, tz=timezone.utc)
        market_open = is_within_trading_week(
            server_datetime, self.holidays, self.break_hours, self.early_close_dates
        )
        missing = (
            missing_candle_times(
                candles, timeframe, self.holidays, self.break_hours, self.early_close_dates
            )
            if candles
            else ()
        )
        latest_time = candles[-1].time if candles else None
        age = server_now - latest_time if latest_time is not None else None
        stale = age is None or (market_open and age > expected_max_age_seconds(timeframe))
        reliable = bool(candles) and not stale and not missing
        return DataHealthReport(
            symbol=symbol,
            timeframe=timeframe,
            candle_count=len(candles),
            latest_candle_time=latest_time,
            age_seconds=age,
            missing_candle_count=len(missing),
            market_open=market_open,
            stale=stale,
            reliable=reliable,
        )

    def require_reliable(self, symbol: str, timeframe: str) -> DataHealthReport:
        report = self.health(symbol, timeframe)
        if not report.reliable:
            raise DataQualityError(
                f"Unreliable data for {symbol} {timeframe}: "
                f"candles={report.candle_count} stale={report.stale} "
                f"missing={report.missing_candle_count}"
            )
        return report
