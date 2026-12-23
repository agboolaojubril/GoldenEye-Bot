from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from ai.external_advisor import build_ai_payload
from ai.models import DISCLAIMER, AdvisoryNote, AdvisoryReport
from config.settings import AISettings


def _report() -> AdvisoryReport:
    return AdvisoryReport(
        symbol="XAUUSD",
        generated_at=1_700_000_000,
        notes=(AdvisoryNote("risk", "info", "No trade approved by risk."),),
        health_ok=True,
        deployment_ready=False,
    )


def test_none_provider_uses_deterministic_advisory() -> None:
    result = build_ai_payload(AISettings(provider="none"), _report())
    assert result.provider == "deterministic_rules"
    assert result.available is True
    assert result.advisory["disclaimer"] == DISCLAIMER
    assert all(note["category"] != "ai_external" for note in result.advisory["notes"])


def test_missing_api_key_falls_back_without_exposing_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected(*_args, **_kwargs):
        raise AssertionError("network must not be called without API key")

    monkeypatch.setattr(httpx, "post", unexpected)
    result = build_ai_payload(AISettings(provider="openai_compatible"), _report())
    assert result.provider == "deterministic_rules"
    assert result.available is False
    assert "deterministic" in result.message.lower()
    assert all(note["category"] != "ai_external" for note in result.advisory["notes"])


def test_http_error_falls_back_to_deterministic_advisory(monkeypatch: pytest.MonkeyPatch) -> None:
    def failing(*_args, **_kwargs):
        raise httpx.ConnectError("network down")

    monkeypatch.setattr(httpx, "post", failing)
    result = build_ai_payload(
        AISettings(provider="openai_compatible", api_key="secret-key-value"), _report()
    )
    assert result.provider == "deterministic_rules"
    assert result.available is False
    assert "secret-key-value" not in str(result.__dict__)
    assert result.advisory["deployment_ready"] is False


def test_successful_external_commentary_is_read_only_note(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = {}

    def ok_post(url, *, headers, json, timeout):
        seen["url"] = url
        seen["headers"] = headers
        seen["json"] = json
        seen["timeout"] = timeout
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"choices": [{"message": {"content": "  Risk controls remain in force.   No order was recommended. "}}]},
        )

    monkeypatch.setattr(httpx, "post", ok_post)
    settings = AISettings(
        provider="openai_compatible",
        api_key="secret-token",
        base_url="https://example.invalid/v1/chat/completions",
        model="test-model",
        timeout_seconds=3.0,
    )
    result = build_ai_payload(settings, _report())
    assert result.available is True
    assert result.provider == "openai_compatible"
    assert result.advisory["deployment_ready"] is False
    note = result.advisory["notes"][-1]
    assert note["category"] == "ai_external"
    assert note["message"] == "Risk controls remain in force. No order was recommended."
    assert note["evidence"]["read_only"] is True
    assert note["evidence"]["risk_authority"] == "independent_risk_engine"
    assert seen["headers"]["Authorization"] == "Bearer secret-token"
    assert seen["json"]["temperature"] == 0
    assert "secret-token" not in seen["json"]["messages"][1]["content"]


def test_unsupported_provider_fails_closed() -> None:
    result = build_ai_payload(
        AISettings(provider="unknown_provider", api_key="secret-token"), _report()
    )
    assert result.available is False
    assert result.provider == "deterministic_rules"
