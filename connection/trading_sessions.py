from __future__ import annotations

from datetime import date, datetime, timezone

from connection.market_data import Candle

TIMEFRAME_SECONDS: dict[str, int] = {
    "M5": 300,
    "M15": 900,
    "H1": 3600,
    "H4": 14400,
    "D1": 86400,
}
MAX_GAP_STEPS = 200_000
DEFAULT_DAILY_BREAK_HOURS: frozenset[int] = frozenset({23, 0})
DEFAULT_EARLY_CLOSE_DATES: frozenset[date] = frozenset(
    {
        date(2026, 5, 25),
        date(2026, 6, 19),
        date(2026, 7, 3),
        date(2026, 9, 7),
        date(2026, 11, 26),
        date(2026, 11, 27),
    }
)
EARLY_CLOSE_START_HOUR = 20
DEFAULT_BROKER_HOLIDAYS: frozenset[date] = frozenset(
    {
        date(2025, 12, 25),
        date(2026, 1, 1),
        date(2026, 4, 3),
        date(2026, 12, 25),
        date(2027, 1, 1),
    }
)


class DataQualityError(RuntimeError):
    pass


def is_within_trading_week(
    server_time: datetime,
    holidays: frozenset[date] = DEFAULT_BROKER_HOLIDAYS,
    break_hours: frozenset[int] = DEFAULT_DAILY_BREAK_HOURS,
    early_close_dates: frozenset[date] = DEFAULT_EARLY_CLOSE_DATES,
) -> bool:
    if server_time.tzinfo is None:
        raise DataQualityError("Server time must be timezone-aware")
    early_close = server_time.date() in early_close_dates and server_time.hour >= EARLY_CLOSE_START_HOUR
    return (
        server_time.weekday() <= 4
        and server_time.date() not in holidays
        and server_time.hour not in break_hours
        and not early_close
    )


def timeframe_step_seconds(timeframe: str) -> int:
    try:
        return TIMEFRAME_SECONDS[timeframe.upper()]
    except KeyError as error:
        raise DataQualityError(f"Unsupported timeframe: {timeframe}") from error


def expected_max_age_seconds(timeframe: str) -> int:
    return 3 * timeframe_step_seconds(timeframe)


def missing_candle_times(
    candles: tuple[Candle, ...],
    timeframe: str,
    holidays: frozenset[date] = DEFAULT_BROKER_HOLIDAYS,
    break_hours: frozenset[int] = DEFAULT_DAILY_BREAK_HOURS,
    early_close_dates: frozenset[date] = DEFAULT_EARLY_CLOSE_DATES,
) -> tuple[int, ...]:
    step = timeframe_step_seconds(timeframe)
    missing: list[int] = []
    for previous, following in zip(candles, candles[1:]):
        candidate = previous.time + step
        steps = 0
        while candidate < following.time:
            steps += 1
            if steps > MAX_GAP_STEPS:
                raise DataQualityError(f"Gap too large to analyse in {timeframe}")
            server_time = datetime.fromtimestamp(candidate, tz=timezone.utc)
            if is_within_trading_week(server_time, holidays, break_hours, early_close_dates):
                missing.append(candidate)
            candidate += step
    return tuple(missing)
