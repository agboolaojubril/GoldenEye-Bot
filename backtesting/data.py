from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Mapping

from config.settings import Settings
from connection.account_manager import AccountManager, SymbolSpec
from connection.market_data import MarketData, validate_candles
from connection.mt5_connector import MT5Connector
from connection.trading_sessions import TIMEFRAME_SECONDS

MAX_BROKER_BARS = 50_000
_HIGHER_TIMEFRAMES = ("M15", "H1", "H4", "D1")


@dataclass(frozen=True)
class HistoricalDataset:
    symbol: str
    candles: Mapping[str, tuple[Candle, ...]]
    spec: SymbolSpec
    initial_balance: float
    harvested_bars: Mapping[str, int]


def load_historical_dataset(
    settings: Settings, *, m5_bars: int = 12_550
) -> HistoricalDataset:
    if m5_bars < 100:
        raise ValueError("m5_bars must be at least 100")
    symbol = settings.mt5.symbol
    with MT5Connector(settings.mt5) as connector:
        market_data = MarketData(connector)
        account_manager = AccountManager(connector)
        spec = account_manager.require_tradeable_symbol(symbol)
        initial_balance = account_manager.snapshot().balance
        m5 = market_data.candles(symbol, "M5", min(m5_bars, MAX_BROKER_BARS))
        span = m5[-1].time - m5[0].time
        candles: dict[str, tuple[Candle, ...]] = {"M5": m5}
        harvested = {"M5": len(m5)}
        for timeframe in _HIGHER_TIMEFRAMES:
            step = TIMEFRAME_SECONDS[timeframe]
            needed = math.ceil(span / step) + 60
            raw = market_data.candles(
                symbol, timeframe, min(MAX_BROKER_BARS, max(60, needed))
            )
            trimmed = tuple(candle for candle in raw if candle.time <= m5[-1].time + step)
            candles[timeframe] = validate_candles(trimmed, symbol, timeframe)
            harvested[timeframe] = len(trimmed)
    return HistoricalDataset(
        symbol=symbol,
        candles=candles,
        spec=spec,
        initial_balance=initial_balance,
        harvested_bars=harvested,
    )


def decision_times_for_dataset(candles: Mapping[str, tuple[Candle, ...]], warmup: int = 50) -> tuple[int, ...]:
    m5 = candles["M5"]
    setup = candles["H1"]
    step = TIMEFRAME_SECONDS["H1"]
    return tuple(
        bar.time + step
        for bar in setup[warmup - 1 :]
        if m5[0].time <= bar.time + step < m5[-1].time
    )
