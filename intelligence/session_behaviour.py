from __future__ import annotations

from datetime import datetime, timezone

from connection.market_data import Candle
from intelligence.models import SessionStats, TradingSession

ASIA_START_HOUR = 0
LONDON_START_HOUR = 9
NEW_YORK_START_HOUR = 14
BROKER_CLOSE_HOUR = 23


def session_for_time(server_time: int) -> TradingSession:
    hour = datetime.fromtimestamp(server_time, tz=timezone.utc).hour
    if ASIA_START_HOUR <= hour < LONDON_START_HOUR:
        return TradingSession.ASIA
    if LONDON_START_HOUR <= hour < NEW_YORK_START_HOUR:
        return TradingSession.LONDON
    if NEW_YORK_START_HOUR <= hour < BROKER_CLOSE_HOUR:
        return TradingSession.NEW_YORK
    return TradingSession.CLOSED


def session_of(candle: Candle) -> TradingSession:
    return session_for_time(candle.time)


def analyse_sessions(candles: tuple[Candle, ...]) -> tuple[SessionStats, ...]:
    groups: dict[TradingSession, list[Candle]] = {}
    for candle in candles:
        groups.setdefault(session_of(candle), []).append(candle)

    stats: list[SessionStats] = []
    for session in (TradingSession.ASIA, TradingSession.LONDON, TradingSession.NEW_YORK):
        items = groups.get(session, ())
        if not items:
            continue
        total_range = sum(item.high - item.low for item in items)
        bullish = sum(1 for item in items if item.close >= item.open)
        stats.append(
            SessionStats(
                session=session,
                candles=len(items),
                total_range=total_range,
                average_range=total_range / len(items),
                bullish_candles=bullish,
                bearish_candles=len(items) - bullish,
                net_range=sum(item.close - item.open for item in items),
            )
        )
    return tuple(stats)
