from __future__ import annotations

import json
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from config.news_config import NewsConfig
from news.gate import CalendarEvent, CalendarSnapshot


class CalendarError(RuntimeError):
    pass


class CalendarProvider(ABC):
    @abstractmethod
    def snapshot(self, now: int, config: NewsConfig) -> CalendarSnapshot:
        raise NotImplementedError


class UnavailableCalendarProvider(CalendarProvider):
    def snapshot(self, now: int, config: NewsConfig) -> CalendarSnapshot:
        return CalendarSnapshot(
            available=False,
            reliable=False,
            fetched_at=0,
            errors=("calendar_provider_not_configured",),
        )


class FileCalendarProvider(CalendarProvider):
    def __init__(self, path: Path) -> None:
        self.path = path

    def snapshot(self, now: int, config: NewsConfig) -> CalendarSnapshot:
        try:
            if not self.path.is_file():
                raise CalendarError("calendar_file_missing")
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, CalendarError) as error:
            return CalendarSnapshot(
                available=False,
                reliable=False,
                fetched_at=0,
                errors=(f"calendar_load_failed:{type(error).__name__}",),
            )

        if not isinstance(raw, dict):
            return self._invalid("calendar_format_invalid")
        fetched_at = raw.get("fetched_at")
        if not isinstance(fetched_at, int) or fetched_at <= 0:
            return self._invalid("calendar_fetched_at_invalid")
        coverage_until = raw.get("coverage_until")
        if coverage_until is not None and (not isinstance(coverage_until, int) or coverage_until <= 0):
            return self._invalid("calendar_coverage_until_invalid")
        events_raw = raw.get("events")
        if not isinstance(events_raw, list):
            return self._invalid("calendar_events_invalid")

        events: list[CalendarEvent] = []
        for index, item in enumerate(events_raw):
            if not isinstance(item, dict):
                return self._invalid("calendar_event_invalid")
            try:
                event = CalendarEvent(
                    event_id=str(item["event_id"]),
                    time=int(item["time"]),
                    currency=str(item["currency"]).upper(),
                    impact=str(item["impact"]).upper(),
                    title=str(item["title"]),
                    source=str(item.get("source", "local_file")),
                )
            except (KeyError, TypeError, ValueError):
                return self._invalid(f"calendar_event_invalid:{index}")
            events.append(event)

        stale = now - fetched_at > config.max_calendar_staleness_seconds
        return CalendarSnapshot(
            available=True,
            reliable=not stale,
            fetched_at=fetched_at,
            events=tuple(events),
            coverage_until=coverage_until,
            errors=() if not stale else ("calendar_stale",),
        )

    @staticmethod
    def _invalid(reason: str) -> CalendarSnapshot:
        return CalendarSnapshot(
            available=False,
            reliable=False,
            fetched_at=0,
            errors=(reason,),
        )


def build_calendar_provider(settings: Any) -> CalendarProvider:
    news = getattr(settings, "news", None)
    provider_name = str(getattr(news, "provider", "none")).lower()
    if provider_name == "file":
        path_value = getattr(news, "file_path", None)
        if not path_value:
            return UnavailableCalendarProvider()
        return FileCalendarProvider(Path(path_value))
    return UnavailableCalendarProvider()
