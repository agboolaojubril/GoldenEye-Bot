from __future__ import annotations

import importlib
import time

import pytest
from fastapi.testclient import TestClient

from backend.api import auth
from config.settings import DashboardSettings, Settings

app_module = importlib.import_module("backend.api.app")


def _settings(configured: bool) -> Settings:
    if not configured:
        return Settings()
    return Settings(
        dashboard=DashboardSettings(
            username="operator",
            password_hash=auth.hash_password("correct-horse-battery", iterations=100_000),
            secret_key="unit-test-secret-key-with-enough-entropy",
        )
    )


def _client(settings: Settings) -> TestClient:
    app_module.settings = settings
    return TestClient(app_module.app)


def test_password_hash_uses_pbkdf2_and_verifies() -> None:
    encoded = auth.hash_password("correct-horse-battery", iterations=100_000)
    assert encoded.startswith("pbkdf2_sha256$100000$")
    assert auth.verify_password("correct-horse-battery", encoded) is True
    assert auth.verify_password("wrong-password", encoded) is False
    assert auth.verify_password("correct-horse-battery", "malformed") is False


def test_session_token_expires_and_rejects_tampering() -> None:
    token = auth.issue_token("operator", "secret", now=1000, ttl=60)
    assert auth.verify_token(token, "secret", now=1059) is not None
    assert auth.verify_token(token, "secret", now=1061) is None
    assert auth.verify_token(token, "wrong-secret", now=1000) is None
    assert auth.verify_token(token + "x", "secret", now=1000) is None


def test_unconfigured_auth_allows_read_but_blocks_operator_actions() -> None:
    with _client(_settings(False)) as client:
        assert client.get("/api/auth/status").json() == {"configured": False, "authenticated": False}
        assert client.post("/api/approvals/any/approve").status_code == 503
        assert client.post("/api/executions/reconcile").status_code == 503
        assert client.post("/api/emergency-stop").status_code == 503


def test_configured_auth_requires_login_for_reads_and_writes() -> None:
    with _client(_settings(True)) as client:
        assert client.get("/api/auth/status").json() == {"configured": True, "authenticated": False}
        assert client.get("/api/dashboard").status_code == 401
        assert client.post("/api/approvals/any/approve").status_code == 401
        assert client.get("/api/health").status_code == 200

        bad = client.post("/api/auth/login", json={"username": "operator", "password": "wrong"})
        assert bad.status_code == 401
        good = client.post("/api/auth/login", json={"username": "operator", "password": "correct-horse-battery"})
        assert good.status_code == 200
        assert "ge_session" in good.cookies
        assert client.get("/api/auth/status").json() == {"configured": True, "authenticated": True}
        assert client.post("/api/approvals/any/approve").status_code == 404
        client.post("/api/auth/logout")
        assert client.get("/api/auth/status").json() == {"configured": True, "authenticated": False}


def test_non_loopback_host_header_is_rejected() -> None:
    with _client(_settings(False)) as client:
        response = client.get("/api/health", headers={"Host": "evil.example"})
        assert response.status_code == 403
        assert "Host header" in response.json()["detail"]


def test_login_rate_limit_locks_after_five_failures() -> None:
    app_module._FAILED_LOGINS.clear()
    with _client(_settings(True)) as client:
        for _ in range(5):
            assert client.post("/api/auth/login", json={"username": "operator", "password": "bad"}).status_code == 401
        locked = client.post("/api/auth/login", json={"username": "operator", "password": "correct-horse-battery"})
        assert locked.status_code == 429
    app_module._FAILED_LOGINS.clear()
