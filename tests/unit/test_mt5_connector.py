from __future__ import annotations

from types import SimpleNamespace

import MetaTrader5 as mt5
import pytest

from config.settings import MT5Settings
from connection.mt5_connector import (
    LiveAccountBlockedError,
    MT5ConnectionError,
    MT5Connector,
)


def fake_account(trade_mode: int) -> SimpleNamespace:
    return SimpleNamespace(
        login=123456,
        server="Some-Demo",
        trade_mode=trade_mode,
        trade_allowed=True,
    )


def test_demo_account_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mt5, "account_info", lambda: fake_account(mt5.ACCOUNT_TRADE_MODE_DEMO))
    MT5Connector().verify_account()


def test_real_account_is_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mt5, "account_info", lambda: fake_account(mt5.ACCOUNT_TRADE_MODE_REAL))
    with pytest.raises(LiveAccountBlockedError):
        MT5Connector().verify_account()


def test_real_account_requires_explicit_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mt5, "account_info", lambda: fake_account(mt5.ACCOUNT_TRADE_MODE_REAL))
    MT5Connector(allow_real_account=True).verify_account()


def test_partial_credentials_are_rejected() -> None:
    with pytest.raises(MT5ConnectionError):
        MT5Connector(MT5Settings(login=123456))._credential_arguments()


def test_no_credentials_attaches_to_running_terminal() -> None:
    assert MT5Connector(MT5Settings(login=None, password=None, server=""))._credential_arguments() is None
