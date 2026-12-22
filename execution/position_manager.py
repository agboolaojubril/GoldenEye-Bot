from __future__ import annotations

from typing import Any

import MetaTrader5 as mt5

from connection.mt5_connector import MT5ConnectionError, MT5Connector
from execution.models import PositionState
from intelligence.models import Direction


class PositionManager:
    def __init__(self, connector: MT5Connector) -> None:
        self.connector = connector

    def positions(self, symbol: str | None = None) -> tuple[PositionState, ...]:
        self.connector.require_connection()
        raw_positions = mt5.positions_get(symbol=symbol) if symbol else mt5.positions_get()
        if raw_positions is None:
            code, _ = mt5.last_error()
            if code == 1:
                return ()
            raise MT5ConnectionError(
                f"Cannot read open positions ({self.connector.last_error()})"
            )
        return tuple(self._to_state(position) for position in raw_positions)

    def has_open_position(self, symbol: str) -> bool:
        return len(self.positions(symbol)) > 0

    @staticmethod
    def _to_state(raw: Any) -> PositionState:
        direction = Direction.BULLISH if int(raw.type) == mt5.POSITION_TYPE_BUY else Direction.BEARISH
        return PositionState(
            ticket=int(raw.ticket),
            symbol=str(raw.symbol),
            direction=direction,
            volume=float(raw.volume),
            price_open=float(raw.price_open),
            stop_loss=float(raw.sl),
            take_profit=float(raw.tp),
            profit=float(raw.profit),
        )
