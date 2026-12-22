from __future__ import annotations

from datetime import datetime, timezone

from connection.market_data import Candle


def make_candle(
    index: int,
    *,
    high: float,
    low: float,
    open_price: float,
    close: float,
    day: int = 21,
    hour: int = 10,
) -> Candle:
    base = int(datetime(2026, 12, day, hour, tzinfo=timezone.utc).timestamp())
    return Candle(base + index * 300, open_price, high, low, close, 10, 15, 0)


def trend_series() -> tuple[Candle, ...]:
    highs = [10, 12, 11, 14, 13, 16, 15, 17]
    lows = [10, 8, 9, 8.5, 9.5, 12, 11.5, 15.5]
    return tuple(
        make_candle(index, high=high, low=low, open_price=low + 0.1, close=high - 0.1)
        for index, (high, low) in enumerate(zip(highs, lows))
    )
