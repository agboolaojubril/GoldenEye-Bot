from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import MetaTrader5 as mt5

from analytics.performance import summarize_performance
from storage.database import create_test_session_factory
from storage.trade_history_sync import sync_closed_trade_history
from storage.trade_journal import JournalEvent, TradeJournal


def _journal(tmp_path: Path) -> TradeJournal:
    factory = create_test_session_factory(f"sqlite:///{tmp_path / 'journal.db'}")
    return TradeJournal(factory)


def test_journal_persists_events_and_ignores_duplicate_keys(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    event = JournalEvent(
        event_key="run-1:proposal:BUY",
        event_type="strategy_proposal",
        event_time=100,
        symbol="XAUUSD",
        direction="BULLISH",
        status="proposed",
        score=85,
        details={"confirmations": ["sweep", "structure"]},
    )

    assert journal.record(event) is True
    assert journal.record(event) is False
    loaded = journal.events(event_type="strategy_proposal")

    assert len(loaded) == 1
    assert loaded[0].event_key == event.event_key
    assert loaded[0].details == {"confirmations": ["sweep", "structure"]}


def test_performance_summary_uses_closed_trade_results(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    for index, profit in enumerate((10.0, -4.0, 2.0, 0.0, -8.0)):
        journal.record(
            JournalEvent(
                event_key=f"close-{index}",
                event_type="trade_closed",
                event_time=index,
                symbol="XAUUSD",
                status="closed",
                profit=profit,
            )
        )

    summary = summarize_performance(journal)

    assert summary.closed_trades == 5
    assert summary.wins == 2
    assert summary.losses == 2
    assert summary.breakeven == 1
    assert summary.net_profit == 0.0
    assert summary.win_rate == 0.4
    assert summary.profit_factor == 1.0
    assert summary.maximum_drawdown == 10.0


def test_performance_summary_handles_empty_journal(tmp_path: Path) -> None:
    summary = summarize_performance(_journal(tmp_path))

    assert summary.closed_trades == 0
    assert summary.win_rate == 0.0
    assert summary.profit_factor is None
    assert summary.maximum_drawdown == 0.0


def test_history_sync_imports_closed_positions_idempotently(monkeypatch, tmp_path: Path) -> None:
    deals = (
        SimpleNamespace(
            symbol="XAUUSD",
            entry=mt5.DEAL_ENTRY_IN,
            position_id=101,
            time=90,
            ticket=1000,
            profit=0.0,
            commission=-0.5,
            swap=0.0,
            fee=0.0,
            volume=0.02,
            price=2000.0,
        ),
        SimpleNamespace(
            symbol="XAUUSD",
            entry=mt5.DEAL_ENTRY_OUT,
            position_id=101,
            time=100,
            ticket=1001,
            profit=12.0,
            commission=-1.0,
            swap=-0.5,
            fee=0.0,
            volume=0.02,
            price=2010.0,
        ),
        SimpleNamespace(
            symbol="XAUUSD",
            entry=mt5.DEAL_ENTRY_OUT,
            position_id=202,
            time=110,
            ticket=1002,
            profit=7.0,
            commission=0.0,
            swap=0.0,
            fee=0.0,
            volume=0.01,
            price=2005.0,
        ),
    )
    monkeypatch.setattr(mt5, "history_deals_get", lambda _start, _end: deals)
    monkeypatch.setattr(
        mt5,
        "positions_get",
        lambda **_kwargs: (SimpleNamespace(identifier=202),),
    )

    class FakeConnector:
        def require_connection(self) -> None:
            pass

        @staticmethod
        def last_error() -> str:
            return "test"

    journal = _journal(tmp_path)
    inserted = sync_closed_trade_history(FakeConnector(), journal, symbol="XAUUSD")

    assert inserted == 1
    assert journal.closed_trade_profits() == (10.0,)
    assert sync_closed_trade_history(FakeConnector(), journal, symbol="XAUUSD") == 0
