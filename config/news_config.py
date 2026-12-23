from __future__ import annotations

from dataclasses import dataclass, field


VOLATILE_USD_EVENT_KEYWORDS: tuple[str, ...] = (
    "cpi",
    "consumer price index",
    "nfp",
    "nonfarm payroll",
    "non-farm payroll",
    "fomc",
    "federal funds",
    "fed chair",
    "powell",
    "interest rate decision",
    "core pce",
    "pce price index",
)

HIGH_IMPACT_USD_EVENTS: tuple[str, ...] = (
    "cpi",
    "ppi",
    "nfp",
    "nonfarm payroll",
    "non-farm payroll",
    "fomc",
    "federal funds",
    "fed chair",
    "interest rate decision",
    "gdp",
    "unemployment",
    "initial jobless claims",
    "retail sales",
    "core pce",
    "pce price index",
    "ism",
    "durable goods",
)


@dataclass(frozen=True)
class NewsConfig:
    currency: str = "USD"
    min_impact: str = "HIGH"
    standard_block_before_minutes: int = 30
    standard_block_after_minutes: int = 30
    volatile_block_before_minutes: int = 60
    volatile_block_after_minutes: int = 60
    max_calendar_staleness_seconds: int = 3600
    volatile_keywords: tuple[str, ...] = VOLATILE_USD_EVENT_KEYWORDS
    high_impact_keywords: tuple[str, ...] = HIGH_IMPACT_USD_EVENTS


DEFAULT_NEWS_CONFIG = NewsConfig()
