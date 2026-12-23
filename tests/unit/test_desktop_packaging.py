from __future__ import annotations

import ast
import shutil
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api import app as api
from config.settings import PROJECT_ROOT, CoreSettings, Settings, TradingMode
from desktop import launcher


def test_startup_validation_defaults_to_analysis_only_and_creates_env(tmp_path: Path) -> None:
    root = tmp_path / "app"
    root.mkdir()
    shutil.copyfile(PROJECT_ROOT / ".env.example", root / ".env.example")
    report = launcher.startup_validation(Settings(), root=root)
    assert report["env_created"] is True
    assert report["effective_mode"] == "ANALYSIS_ONLY"
    assert report["orders_permitted"] is False
    env_text = (root / ".env").read_text(encoding="utf-8")
    assert (root / ".env").is_file()
    assert not any(line.startswith(("MT5_LOGIN=", "MT5_PASSWORD=", "DASHBOARD_SECRET_KEY=")) for line in env_text.splitlines())


def test_startup_validation_rejects_live_autonomous(tmp_path: Path) -> None:
    settings = Settings(
        core=CoreSettings(
            trading_mode=TradingMode.LIVE_AUTONOMOUS,
            environment="production",
            live_authorized=True,
            live_validation_passed=True,
            live_forward_demo_passed=True,
            live_recovery_tests_passed=True,
            live_risk_confirmed=True,
            live_broker_execution_verified=True,
        )
    )
    with pytest.raises(RuntimeError, match="Live autonomous mode"):
        launcher.startup_validation(settings, root=tmp_path)


def test_pyinstaller_spec_bundles_ui_and_no_credentials() -> None:
    spec = (PROJECT_ROOT / "desktop" / "golden_eye.spec").read_text(encoding="utf-8")
    assert '"launcher.py"' in spec
    assert '"desktop"' in spec
    assert '"backend.api.app"' in spec
    assert "frontend/dist" in spec
    assert ".env.example" in spec
    assert "DASHBOARD_PASSWORD_HASH=" not in spec


def test_sanitize_env_comments_empty_credential_lines() -> None:
    text = "MT5_LOGIN=\nMT5_PASSWORD=secret\nDASHBOARD_SECRET_KEY=\nMT5_SYMBOL=XAUUSD\n"
    result = launcher.sanitize_env_text(text)
    assert result.startswith("# MT5_LOGIN=")
    assert "MT5_PASSWORD=secret" in result
    assert "# DASHBOARD_SECRET_KEY=" in result
    assert "MT5_SYMBOL=XAUUSD" in result


def test_pyinstaller_spec_is_valid_python() -> None:
    spec = (PROJECT_ROOT / "desktop" / "golden_eye.spec").read_text(encoding="utf-8")
    ast.parse(spec)


def test_frozen_user_data_dir_uses_appdata(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert launcher.user_data_dir() == tmp_path / "GoldenEye"
    assert (tmp_path / "GoldenEye").is_dir()


def test_build_engine_creates_sqlite_parent(tmp_path: Path) -> None:
    from storage.database import build_engine

    target = tmp_path / "data" / "golden_eye.db"
    build_engine(f"sqlite:///{target}")
    assert target.parent.is_dir()


def test_startup_validation_uses_separate_config_dir(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle"
    config = tmp_path / "config"
    bundle.mkdir()
    config.mkdir()
    shutil.copyfile(PROJECT_ROOT / ".env.example", bundle / ".env.example")
    report = launcher.startup_validation(Settings(), root=bundle, config_dir=config)
    assert report["env_created"] is True
    assert report["config_dir"] == str(config)
    assert (config / ".env").is_file()
    assert not (bundle / ".env").exists()


def test_bundled_ui_served_on_loopback_root() -> None:
    with TestClient(api.app) as client:
        assert client.get("/", headers={"Host": "evil.example"}).status_code == 403
        response = client.get("/")
        assert response.status_code == 200
        assert '<div id="root">' in response.text
