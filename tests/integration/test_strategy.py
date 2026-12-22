from __future__ import annotations

import os
from pathlib import Path

import pytest

from connection.account_manager import AccountManager
from connection.market_data import MarketData
from connection.market_data_engine import MarketDataEngine
from connection.mt5_connector import MT5Connector
from intelligence.analyser import IntelligenceAnalyser
from intelligence.session_behaviour import session_for_time
from storage.database import create_test_session_factory
from strategy.strategy_engine import StrategyContext, StrategyEngine

pytestmark = pytest.mark.skipif(
    os.getenv("GOLDEN_EYE_RUN_MT5_TESTS") != "1",
    reason="Set GOLDEN_EYE_RUN_MT5_TESTS=1 to run live demo MT5 integration tests",
)


@pytest.fixture()
def live_inputs(tmp_path: Path):
    connector = MT5Connector()
    connector.connect()
    market_data = MarketData(connector)
    factory = create_test_session_factory(f"sqlite:///{tmp_path / 'strategy.db'}")
    engine = MarketDataEngine(connector, market_data, factory)
    engine.sync_all("XAUUSD", count=500)
    report = IntelligenceAnalyser(engine, "XAUUSD").analyse()
    tick = market_data.tick("XAUUSD")
    spec = AccountManager(connector).symbol_spec("XAUUSD")
    yield report, tick, spec
    connector.disconnect()


def test_strategy_evaluates_live_report_without_orders(live_inputs) -> None:
    report, tick, spec = live_inputs
    context = StrategyContext(
        price=tick.mid,
        spread_points=int(round(tick.spread_price / spec.point)),
        server_time=tick.time,
        session=session_for_time(tick.time),
    )
    result = StrategyEngine().evaluate(report, context)

    assert result.symbol == "XAUUSD"
    assert len(result.proposals) + len(result.rejected) >= 1
    for proposal in result.proposals:
        assert proposal.score >= 70
        assert proposal.risk_reward >= 2.0
        assert proposal.entry > 0
        if proposal.direction.value == "BULLISH":
            assert proposal.stop_loss < proposal.entry < proposal.take_profit
        else:
            assert proposal.take_profit < proposal.entry < proposal.stop_loss
    for rejection in result.rejected:
        assert rejection.reasons
        assert rejection.created_at > 0
