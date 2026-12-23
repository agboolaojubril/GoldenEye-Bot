from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from ai.models import AdvisoryNote, AdvisoryReport, DISCLAIMER
from config.settings import AISettings

SYSTEM_PROMPT = (
    "You are a read-only trading journal summarizer for XAUUSD. "
    "Summarize only the provided deterministic facts in at most 3 short sentences. "
    "Never recommend orders, entry prices, position sizes or risk changes. "
    "Never invent prices, news or data. Never claim certainty or guaranteed returns. "
    "State that the independent risk engine has final authority."
)


@dataclass(frozen=True)
class ExternalAdvisoryResult:
    provider: str
    configured_provider: str
    available: bool
    message: str
    advisory: dict[str, Any]


def _facts_payload(report: AdvisoryReport) -> dict[str, Any]:
    return {
        "symbol": report.symbol,
        "health_ok": report.health_ok,
        "notes": [
            {
                "category": note.category,
                "severity": note.severity,
                "message": note.message,
                "evidence": note.evidence,
            }
            for note in report.notes
        ],
    }


def _clean_response(payload: Any) -> str | None:
    try:
        choices = payload["choices"]
        text = choices[0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return None
    if not isinstance(text, str):
        return None
    cleaned = " ".join(text.split()).strip()
    return cleaned[:600] if cleaned else None


def _call_openai_compatible(settings: AISettings, facts: dict[str, Any]) -> str | None:
    key = settings.api_key.get_secret_value() if settings.api_key else ""
    endpoint = (settings.base_url or "").strip()
    if not key or not endpoint:
        return None
    body = {
        "model": settings.model,
        "temperature": 0,
        "max_tokens": 200,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": str(facts)},
        ],
    }
    response = httpx.post(
        endpoint,
        headers={"Authorization": f"Bearer {key}"},
        json=body,
        timeout=settings.timeout_seconds,
    )
    response.raise_for_status()
    return _clean_response(response.json())


def build_ai_payload(settings: AISettings, report: AdvisoryReport) -> ExternalAdvisoryResult:
    provider = settings.provider.strip().lower()
    if provider == "none":
        return ExternalAdvisoryResult(
            provider="deterministic_rules",
            configured_provider=provider,
            available=True,
            message="Deterministic read-only advisory from verified closed-candle data; no external AI provider.",
            advisory=report.to_dict(),
        )

    facts = _facts_payload(report)
    try:
        if provider != "openai_compatible":
            raise ValueError("unsupported_ai_provider")
        text = _call_openai_compatible(settings, facts)
        if text is None:
            raise ValueError("empty_external_advisory")
    except (httpx.HTTPError, ValueError, TypeError) as error:
        reason = type(error).__name__
        return ExternalAdvisoryResult(
            provider="deterministic_rules",
            configured_provider=provider,
            available=False,
            message=f"External AI unavailable ({reason}); deterministic read-only advisory used instead.",
            advisory=report.to_dict(),
        )

    enriched = AdvisoryReport(
        symbol=report.symbol,
        generated_at=report.generated_at,
        notes=(
            *report.notes,
            AdvisoryNote(
                "ai_external",
                "info",
                text,
                {
                    "provider": provider,
                    "read_only": True,
                    "risk_authority": "independent_risk_engine",
                    "disclaimer": DISCLAIMER,
                },
            ),
        ),
        health_ok=report.health_ok,
        deployment_ready=False,
    )
    return ExternalAdvisoryResult(
        provider=provider,
        configured_provider=provider,
        available=True,
        message=f"Read-only external commentary from {provider}; deterministic advisory remains authoritative.",
        advisory=enriched.to_dict(),
    )
