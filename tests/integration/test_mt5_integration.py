from __future__ import annotations

import os
import time

import pytest

from config.strategy_config import TIMEFRAMES
from connection.account_manager import AccountManager
from connection.market_data import MarketData
from connection.mt5_connector import MT5Connector

pytestmark = pytest.mark.skipif(
    os.getenv("GOLDEN_EYE_RUN_MT5_TESTS") != "1",
    reason="Set GOLDEN_EYE_RUN_MT5_TESTS=1 to run live demo MT5 integration tests",
)


@pytest.fixture()
def connector() -> MT5Connector:
    connection = MT5Connector()
    connection.connect()
    yield connection
    connection.disconnect()


def test_demo_account_is_verified(connector: MT5Connector) -> None:
    account = AccountManager(connector).snapshot()
    assert account.is_demo is True
    assert account.login > 0
    assert account.server
    assert account.equity > 0
    assert account.balance > 0


def test_xauusd_symbol_specification(connector: MT5Connector) -> None:
    spec = AccountManager(connector).require_tradeable_symbol("XAUUSD")
    assert spec.digits > 0
    assert spec.point > 0
    assert spec.contract_size > 0
    assert spec.tick_size > 0
    assert spec.tick_value > 0
    assert spec.volume_min > 0
    assert spec.volume_max >= spec.volume_min
    assert spec.volume_step > 0
    assert spec.is_tradeable is True


def test_live_price_and_all_timeframes(connector: MT5Connector) -> None:
    manager = AccountManager(connector)
    market_data = MarketData(connector)
    spec = manager.symbol_spec("XAUUSD")
    tick = market_data.fresh_tick("XAUUSD", max_age_seconds=60)
    assert tick.bid > 0
    assert tick.ask >= tick.bid
    server_age = tick.age_seconds(time.time() + connector.server_time_offset_seconds)
    assert 0 <= server_age <= 60
    assert market_data.spread_is_acceptable(tick, spec, 50) is True

    for timeframe in TIMEFRAMES:
        candles = market_data.candles("XAUUSD", timeframe, count=10)
        assert len(candles) == 10
        assert candles[-1].time >= candles[0].time


def test_disconnect_and_reconnect(connector: MT5Connector) -> None:
    assert connector.connected is True
    connector.disconnect()
    assert connector.connected is False
    connector.connect()
    assert connector.connected is True
    account = AccountManager(connector).snapshot()
    assert account.is_demo is True
