from __future__ import annotations

import json

import pytest

from config.news_config import NewsConfig
from news.calendar import FileCalendarProvider, UnavailableCalendarProvider
from news.gate import CalendarEvent, CalendarSnapshot, NewsGate
from risk.models import RiskContext
from risk.risk_engine import RiskEngine
from tests.unit.test_risk_engine import _context, _proposal, _symbol_spec


def _event(time: int, title: str = "CPI", impact: str = "HIGH") -> CalendarEvent:
    return CalendarEvent(
        event_id="usd-cpi",
        time=time,
        currency="USD",
        impact=impact,
        title=title,
        source="test",
    )


def test_unavailable_calendar_blocks_new_entries() -> None:
    decision = NewsGate().evaluate(UnavailableCalendarProvider().snapshot(1_700_000_000, NewsConfig()), 1_700_000_000)
    assert decision.allow_new_entries is False
    assert "calendar_unavailable" in decision.reasons


def test_stale_calendar_blocks_new_entries() -> None:
    config = NewsConfig(max_calendar_staleness_seconds=3600)
    snapshot = CalendarSnapshot(available=True, reliable=True, fetched_at=1_000_000, events=())
    decision = NewsGate(config).evaluate(snapshot, 1_000_000 + 3601)
    assert decision.allow_new_entries is False
    assert "calendar_stale" in decision.reasons


def test_standard_high_impact_window_30_minutes() -> None:
    now = 1_700_000_000
    config = NewsConfig()
    snapshot = CalendarSnapshot(
        available=True,
        reliable=True,
        fetched_at=now - 60,
        events=(_event(now + 29 * 60, title="Retail Sales"),),
        coverage_until=now + 86400,
    )
    decision = NewsGate(config).evaluate(snapshot, now)
    assert decision.allow_new_entries is False
    assert any(reason.startswith("news_window_standard:") for reason in decision.reasons)


def test_volatile_high_impact_window_60_minutes() -> None:
    now = 1_700_000_000
    config = NewsConfig()
    snapshot = CalendarSnapshot(
        available=True,
        reliable=True,
        fetched_at=now - 60,
        events=(_event(now + 59 * 60, title="FOMC Interest Rate Decision"),),
        coverage_until=now + 86400,
    )
    decision = NewsGate(config).evaluate(snapshot, now)
    assert decision.allow_new_entries is False
    assert any(reason.startswith("news_window_volatile:") for reason in decision.reasons)


def test_outside_news_window_allows_entries() -> None:
    now = 1_700_000_000
    config = NewsConfig()
    snapshot = CalendarSnapshot(
        available=True,
        reliable=True,
        fetched_at=now - 60,
        events=(_event(now + 61 * 60, title="CPI"),),
        coverage_until=now + 86400,
    )
    decision = NewsGate(config).evaluate(snapshot, now)
    assert decision.allow_new_entries is True
    assert decision.reasons == ()


def test_low_impact_and_non_usd_events_do_not_block() -> None:
    now = 1_700_000_000
    config = NewsConfig()
    low = CalendarEvent("eur-low", now, "EUR", "LOW", "GermanIFO", "test")
    snapshot = CalendarSnapshot(
        available=True,
        reliable=True,
        fetched_at=now - 60,
        events=(low,),
        coverage_until=now + 86400,
    )
    assert NewsGate(config).evaluate(snapshot, now).allow_new_entries is True


def test_file_calendar_provider_invalid_data_fails_safe(tmp_path) -> None:
    target = tmp_path / "calendar.json"
    target.write_text(json.dumps({"fetched_at": 1, "events": "broken"}), encoding="utf-8")
    snapshot = FileCalendarProvider(target).snapshot(1_700_000_000, NewsConfig())
    assert snapshot.available is False
    assert NewsGate().evaluate(snapshot, 1_700_000_000).allow_new_entries is False


def test_risk_engine_vetoes_on_news_block_reasons() -> None:
    result = RiskEngine().evaluate(
        _proposal(),
        _context(news_block_reasons=("calendar_unavailable",)),
        _symbol_spec(),
    )
    assert result.approved == ()
    assert "news_restriction_active" in result.rejected[0].reasons
    assert "calendar_unavailable" in result.rejected[0].reasons
