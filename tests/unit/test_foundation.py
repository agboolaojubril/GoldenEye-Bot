from __future__ import annotations

import sys

import pytest

import main
from config.logging_config import LOG_FILE, configure_logging, get_logger
from config.risk_limits import DEFAULT_RISK_LIMITS
from config.settings import (
    PROJECT_ROOT,
    CoreSettings,
    Settings,
    TradingMode,
    load_settings,
)


def test_default_settings_are_analysis_only() -> None:
    settings = load_settings()
    assert settings.core.trading_mode is TradingMode.ANALYSIS_ONLY
    assert settings.effective_mode is TradingMode.ANALYSIS_ONLY
    assert settings.orders_permitted is False


def test_demo_mode_is_blocked_without_authorization() -> None:
    settings = Settings(core=CoreSettings(trading_mode=TradingMode.DEMO_AUTONOMOUS))
    assert settings.effective_mode is TradingMode.ANALYSIS_ONLY
    assert "DEMO_AUTHORIZED=false" in settings.mode_blockers


def test_human_approved_demo_mode_requires_demo_authorization() -> None:
    settings = Settings(core=CoreSettings(trading_mode=TradingMode.HUMAN_APPROVED_DEMO))
    assert settings.effective_mode is TradingMode.ANALYSIS_ONLY
    assert settings.orders_permitted is False
    assert "DEMO_AUTHORIZED=false" in settings.mode_blockers
    unlocked = Settings(
        core=CoreSettings(
            trading_mode=TradingMode.HUMAN_APPROVED_DEMO, demo_authorized=True
        )
    )
    assert unlocked.effective_mode is TradingMode.HUMAN_APPROVED_DEMO
    assert unlocked.orders_permitted is True


def test_live_mode_is_blocked_without_every_gate() -> None:
    core = CoreSettings(
        trading_mode=TradingMode.LIVE_AUTONOMOUS,
        environment="production",
        live_authorized=True,
    )
    assert Settings(core=core).effective_mode is TradingMode.ANALYSIS_ONLY
    assert "VALIDATION_PASSED" in Settings(core=core).mode_blockers


def test_live_mode_remains_blocked_in_development() -> None:
    core = CoreSettings(
        trading_mode=TradingMode.LIVE_AUTONOMOUS,
        live_authorized=True,
        live_validation_passed=True,
        live_forward_demo_passed=True,
        live_recovery_tests_passed=True,
        live_risk_confirmed=True,
        live_broker_execution_verified=True,
    )
    settings = Settings(core=core)
    assert settings.effective_mode is TradingMode.ANALYSIS_ONLY
    assert "ENVIRONMENT!=production" in settings.mode_blockers


def test_live_mode_requires_explicit_complete_unlock() -> None:
    core = CoreSettings(
        trading_mode=TradingMode.LIVE_AUTONOMOUS,
        environment="production",
        live_authorized=True,
        live_validation_passed=True,
        live_forward_demo_passed=True,
        live_recovery_tests_passed=True,
        live_risk_confirmed=True,
        live_broker_execution_verified=True,
    )
    settings = Settings(core=core)
    assert settings.effective_mode is TradingMode.LIVE_AUTONOMOUS
    assert settings.orders_permitted is True


def test_risk_limits_match_project_specification() -> None:
    limits = DEFAULT_RISK_LIMITS
    assert limits.risk_per_trade == pytest.approx(0.0025)
    assert limits.max_daily_loss == pytest.approx(0.005)
    assert limits.max_weekly_loss == pytest.approx(0.015)
    assert limits.max_trades_per_day == 2
    assert limits.max_positions == 1
    assert limits.mandatory_stop_loss is True
    assert limits.martingale_permitted is False
    assert limits.grid_permitted is False
    assert limits.averaging_down_permitted is False


def test_database_path_is_inside_project() -> None:
    settings = load_settings()
    assert settings.database_path == PROJECT_ROOT / "data" / "golden_eye.db"


def test_logging_is_configured_and_writes_to_disk() -> None:
    configure_logging("INFO")
    get_logger("golden_eye.test").info("foundation smoke test")
    assert LOG_FILE.exists()
    assert LOG_FILE.stat().st_size > 0


def test_strategy_flag_dispatches_to_strategy_evaluator(monkeypatch) -> None:
    settings = load_settings()
    calls = []

    monkeypatch.setattr(sys, "argv", ["main.py", "--strategy"])
    monkeypatch.setattr(main, "load_settings", lambda: settings)
    monkeypatch.setattr(main, "configure_logging", lambda _level: None)
    monkeypatch.setattr(main, "report_mode", lambda _settings: None)
    monkeypatch.setattr(main, "evaluate_strategy", lambda value: calls.append(value) or 23)

    assert main.main() == 23
    assert calls == [settings]


def test_risk_flag_dispatches_to_risk_evaluator(monkeypatch) -> None:
    settings = load_settings()
    calls = []

    monkeypatch.setattr(sys, "argv", ["main.py", "--risk"])
    monkeypatch.setattr(main, "load_settings", lambda: settings)
    monkeypatch.setattr(main, "configure_logging", lambda _level: None)
    monkeypatch.setattr(main, "report_mode", lambda _settings: None)
    monkeypatch.setattr(main, "evaluate_risk", lambda value: calls.append(value) or 24)

    assert main.main() == 24
    assert calls == [settings]
