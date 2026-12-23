from __future__ import annotations

from dataclasses import dataclass

from config.news_config import DEFAULT_NEWS_CONFIG, NewsConfig


@dataclass(frozen=True)
class CalendarEvent:
    event_id: str
    time: int
    currency: str
    impact: str
    title: str
    source: str


@dataclass(frozen=True)
class CalendarSnapshot:
    available: bool
    reliable: bool
    fetched_at: int
    events: tuple[CalendarEvent, ...] = ()
    errors: tuple[str, ...] = ()
    coverage_until: int | None = None


@dataclass(frozen=True)
class NewsDecision:
    allow_new_entries: bool
    reasons: tuple[str, ...]
    blocking_events: tuple[CalendarEvent, ...] = ()
    snapshot: CalendarSnapshot | None = None


class NewsGate:
    def __init__(self, config: NewsConfig = DEFAULT_NEWS_CONFIG) -> None:
        self.config = config

    def evaluate(self, snapshot: CalendarSnapshot, now: int) -> NewsDecision:
        reasons: list[str] = list(snapshot.errors)
        if not snapshot.available:
            reasons.append("calendar_unavailable")
        elif not snapshot.reliable:
            reasons.append("calendar_unreliable")
        elif snapshot.fetched_at <= 0 or now - snapshot.fetched_at > self.config.max_calendar_staleness_seconds:
            reasons.append("calendar_stale")
        elif snapshot.coverage_until is not None and snapshot.coverage_until < now:
            reasons.append("calendar_expired")

        blocking: list[CalendarEvent] = []
        if not reasons:
            for event in snapshot.events:
                if event.currency.upper() != self.config.currency.upper():
                    continue
                if event.impact.upper() != self.config.min_impact.upper():
                    continue
                title = event.title.lower()
                is_volatile = any(keyword in title for keyword in self.config.volatile_keywords)
                before = (
                    self.config.volatile_block_before_minutes
                    if is_volatile
                    else self.config.standard_block_before_minutes
                ) * 60
                after = (
                    self.config.volatile_block_after_minutes
                    if is_volatile
                    else self.config.standard_block_after_minutes
                ) * 60
                if event.time - before <= now <= event.time + after:
                    blocking.append(event)
                    window = "volatile" if is_volatile else "standard"
                    reasons.append(f"news_window_{window}:{event.event_id}")

        return NewsDecision(
            allow_new_entries=not reasons,
            reasons=tuple(dict.fromkeys(reasons)),
            blocking_events=tuple(blocking),
            snapshot=snapshot,
        )
