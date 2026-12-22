from __future__ import annotations

from datetime import date, datetime, timezone

from connection.market_data import Candle
from connection.trading_sessions import (
    DEFAULT_BROKER_HOLIDAYS,
    DEFAULT_DAILY_BREAK_HOURS,
    DEFAULT_EARLY_CLOSE_DATES,
    is_within_trading_week,
    missing_candle_times,
)


class BrokerHours:
    def __init__(
        self,
        holidays: frozenset[date] = DEFAULT_BROKER_HOLIDAYS,
        break_hours: frozenset[int] = DEFAULT_DAILY_BREAK_HOURS,
        early_close_dates: frozenset[date] = DEFAULT_EARLY_CLOSE_DATES,
    ) -> None:
        self.holidays = holidays
        self.break_hours = break_hours
        self.early_close_dates = early_close_dates

    def is_open(self, timestamp: int) -> bool:
        return is_within_trading_week(
            datetime.fromtimestamp(timestamp, tz=timezone.utc),
            self.holidays,
            self.break_hours,
            self.early_close_dates,
        )

    def swap_nights(
        self,
        entry_time: int,
        exit_time: int,
        triple_weekday: int = 2,
    ) -> int:
        if exit_time <= entry_time:
            return 0
        first = datetime.fromtimestamp(entry_time, tz=timezone.utc).date()
        last = datetime.fromtimestamp(exit_time, tz=timezone.utc).date()
        nights = 0
        day = first
        while day <= last:
            rollover = int(
                datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp()
            )
            if entry_time < rollover <= exit_time:
                if day.weekday() <= 4 and day not in self.holidays:
                    nights += 3 if day.weekday() == triple_weekday else 1
            day = date.fromordinal(day.toordinal() + 1)
        return nights

    def missing_bars(
        self, candles: tuple[Candle, ...], timeframe: str
    ) -> tuple[int, ...]:
        return missing_candle_times(
            candles,
            timeframe,
            self.holidays,
            self.break_hours,
            self.early_close_dates,
        )
