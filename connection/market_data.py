from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import MetaTrader5 as mt5

from config.logging_config import get_logger
from config.strategy_config import TIMEFRAMES
from connection.account_manager import SymbolSpec
from connection.mt5_connector import MT5Connector

logger = get_logger(__name__)

TIMEFRAME_CONSTANTS: dict[str, int] = {
    timeframe: getattr(mt5, f"TIMEFRAME_{timeframe}") for timeframe in TIMEFRAMES
}


class MarketDataError(RuntimeError):
    pass


@dataclass(frozen=True)
class Tick:
    time: int
    bid: float
    ask: float
    last: float
    volume: float

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2.0

    @property
    def spread_price(self) -> float:
        return self.ask - self.bid

    def age_seconds(self, now: float | None = None) -> float:
        current = time.time() if now is None else now
        return current - self.time


@dataclass(frozen=True)
class Candle:
    time: int
    open: float
    high: float
    low: float
    close: float
    tick_volume: int
    spread_points: int
    real_volume: int

    @property
    def server_time(self) -> datetime:
        return datetime.fromtimestamp(self.time, tz=timezone.utc)


def validate_candles(
    candles: tuple[Candle, ...], symbol: str, timeframe: str
) -> tuple[Candle, ...]:
    if not candles:
        raise MarketDataError(f"No candles returned for {symbol} {timeframe}")
    previous_time = 0
    for candle in candles:
        if candle.time <= previous_time:
            raise MarketDataError(
                f"Unordered or duplicate candle times for {symbol} {timeframe}: {candle.time}"
            )
        previous_time = candle.time
        prices = (candle.open, candle.high, candle.low, candle.close)
        if any(price <= 0 for price in prices):
            raise MarketDataError(f"Non-positive OHLC price for {symbol} {timeframe}")
        if candle.high < max(prices) or candle.low > min(prices):
            raise MarketDataError(f"Inconsistent OHLC values for {symbol} {timeframe}")
    return candles


def validate_tick(tick: Tick, symbol: str) -> Tick:
    if tick.bid <= 0 or tick.ask <= 0:
        raise MarketDataError(f"Invalid bid/ask for {symbol}")
    if tick.ask < tick.bid:
        raise MarketDataError(f"Ask below bid for {symbol}")
    return tick


class MarketData:
    def __init__(self, connector: MT5Connector) -> None:
        self.connector = connector

    def tick(self, symbol: str) -> Tick:
        self.connector.require_connection()
        raw: Any = mt5.symbol_info_tick(symbol)
        if raw is None:
            raise MarketDataError(f"No tick for {symbol} ({self.connector.last_error()})")
        return validate_tick(
            Tick(
                time=int(raw.time),
                bid=float(raw.bid),
                ask=float(raw.ask),
                last=float(raw.last),
                volume=float(raw.volume_real or raw.volume),
            ),
            symbol,
        )

    def fresh_tick(self, symbol: str, max_age_seconds: float = 30.0) -> Tick:
        tick = self.tick(symbol)
        server_now = time.time() + self.connector.server_time_offset_seconds
        age = tick.age_seconds(server_now)
        if age > max_age_seconds:
            raise MarketDataError(f"Stale tick for {symbol}: {age:.1f}s old")
        logger.debug("Fresh tick %s bid=%.2f ask=%.2f age=%.1fs", symbol, tick.bid, tick.ask, age)
        return tick

    def candles(self, symbol: str, timeframe: str, count: int = 500) -> tuple[Candle, ...]:
        constant = self._timeframe(timeframe)
        self.connector.require_connection()
        raw: Any = mt5.copy_rates_from_pos(symbol, constant, 0, count)
        if raw is None or len(raw) == 0:
            raise MarketDataError(f"No candles returned for {symbol} {timeframe}")
        candles = tuple(
            Candle(
                time=int(row["time"]),
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
                tick_volume=int(row["tick_volume"]),
                spread_points=int(row["spread"]),
                real_volume=int(row["real_volume"]),
            )
            for row in raw
        )
        return validate_candles(candles, symbol, timeframe)

    def candles_range(
        self, symbol: str, timeframe: str, start: datetime, end: datetime
    ) -> tuple[Candle, ...]:
        if end.tzinfo is None:
            raise MarketDataError("Historical range end must be timezone-aware")
        server_now = time.time() + self.connector.server_time_offset_seconds
        if end.timestamp() > server_now:
            raise MarketDataError("Historical range must end at or before the broker server time")
        constant = self._timeframe(timeframe)
        self.connector.require_connection()
        raw: Any = mt5.copy_rates_range(symbol, constant, start, end)
        if raw is None or len(raw) == 0:
            raise MarketDataError(f"No candles in range for {symbol} {timeframe}")
        candles = tuple(
            Candle(
                time=int(row["time"]),
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
                tick_volume=int(row["tick_volume"]),
                spread_points=int(row["spread"]),
                real_volume=int(row["real_volume"]),
            )
            for row in raw
        )
        return validate_candles(candles, symbol, timeframe)

    @staticmethod
    def spread_is_acceptable(tick: Tick, spec: SymbolSpec, max_points: int) -> bool:
        spread_points = round(tick.spread_price / spec.point) if spec.point else 0
        return 0 < spread_points <= max_points

    @staticmethod
    def _timeframe(timeframe: str) -> int:
        try:
            return TIMEFRAME_CONSTANTS[timeframe.upper()]
        except KeyError as error:
            raise MarketDataError(f"Unsupported timeframe: {timeframe}") from error
