from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import MetaTrader5 as mt5

from connection.mt5_connector import MT5ConnectionError, MT5Connector
from storage.trade_journal import JournalEvent, TradeJournal


def sync_closed_trade_history(
    connector: MT5Connector,
    journal: TradeJournal,
    *,
    symbol: str | None = None,
) -> int:
    connector.require_connection()
    start = datetime(2000, 1, 1, tzinfo=timezone.utc)
    end = datetime.now(timezone.utc)
    deals = mt5.history_deals_get(start, end)
    if deals is None:
        raise MT5ConnectionError(
            f"Cannot read deal history ({connector.last_error()})"
        )

    active_positions = mt5.positions_get(symbol=symbol) if symbol else mt5.positions_get()
    if active_positions is None:
        code, _ = mt5.last_error()
        if code != 1:
            raise MT5ConnectionError(
                f"Cannot read positions for history sync ({connector.last_error()})"
            )
        active_positions = ()
    active_ids = {int(position.identifier) for position in active_positions}

    closing_entries = {mt5.DEAL_ENTRY_OUT, mt5.DEAL_ENTRY_OUT_BY}
    grouped: dict[int, list[Any]] = {}
    for deal in deals:
        if symbol is not None and str(deal.symbol) != symbol:
            continue
        position_id = int(deal.position_id)
        if position_id in active_ids:
            continue
        grouped.setdefault(position_id, []).append(deal)

    inserted = 0
    for position_id, position_deals in grouped.items():
        position_deals.sort(key=lambda deal: (int(deal.time), int(deal.ticket)))
        closing_deals = [
            deal for deal in position_deals if int(deal.entry) in closing_entries
        ]
        if not closing_deals:
            continue
        closing = closing_deals[-1]
        net_profit = sum(
            float(deal.profit)
            + float(getattr(deal, "commission", 0.0))
            + float(getattr(deal, "swap", 0.0))
            + float(getattr(deal, "fee", 0.0))
            for deal in position_deals
        )
        inserted += journal.record(
            JournalEvent(
                event_key=f"mt5-position-close-{position_id}",
                event_type="trade_closed",
                event_time=int(closing.time),
                symbol=str(closing.symbol),
                direction="",
                status="closed",
                ticket=position_id,
                volume=sum(float(deal.volume) for deal in closing_deals),
                entry=float(closing.price),
                profit=net_profit,
                details={
                    "deal_tickets": [int(deal.ticket) for deal in position_deals],
                    "gross_profit": sum(float(deal.profit) for deal in position_deals),
                    "commission": sum(
                        float(getattr(deal, "commission", 0.0)) for deal in position_deals
                    ),
                    "swap": sum(float(getattr(deal, "swap", 0.0)) for deal in position_deals),
                    "fee": sum(float(getattr(deal, "fee", 0.0)) for deal in position_deals),
                    "closing_deal_tickets": [
                        int(deal.ticket) for deal in closing_deals
                    ],
                },
            )
        )
    return inserted
