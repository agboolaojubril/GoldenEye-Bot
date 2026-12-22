from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import MetaTrader5 as mt5

from config.logging_config import get_logger
from connection.mt5_connector import MT5ConnectionError

if TYPE_CHECKING:
    from connection.mt5_connector import MT5Connector

logger = get_logger(__name__)


@dataclass(frozen=True)
class AccountSnapshot:
    login: int
    server: str
    currency: str
    balance: float
    equity: float
    profit: float
    margin: float
    margin_free: float
    leverage: int
    trade_mode: int
    trade_allowed: bool
    name: str
    company: str

    @property
    def is_demo(self) -> bool:
        return self.trade_mode == mt5.ACCOUNT_TRADE_MODE_DEMO

    @property
    def mode_label(self) -> str:
        return {mt5.ACCOUNT_TRADE_MODE_DEMO: "DEMO", mt5.ACCOUNT_TRADE_MODE_REAL: "REAL"}.get(
            self.trade_mode, "CONTEST"
        )


@dataclass(frozen=True)
class SymbolSpec:
    symbol: str
    digits: int
    point: float
    spread_points: int
    contract_size: float
    tick_size: float
    tick_value: float
    volume_min: float
    volume_max: float
    volume_step: float
    profit_currency: str
    stops_level_points: int
    trade_mode: int
    swap_mode: int = 0
    swap_long: float = 0.0
    swap_short: float = 0.0

    @property
    def spread_price(self) -> float:
        return self.spread_points * self.point

    @property
    def is_tradeable(self) -> bool:
        return self.trade_mode == mt5.SYMBOL_TRADE_MODE_FULL

    @property
    def swap_long_cost_per_lot(self) -> float:
        if self.swap_mode == 1:
            return abs(self.swap_long) * self.point * self.contract_size
        if self.swap_mode == 2:
            return abs(self.swap_long)
        return 0.0

    @property
    def swap_short_cost_per_lot(self) -> float:
        if self.swap_mode == 1:
            return abs(self.swap_short) * self.point * self.contract_size
        if self.swap_mode == 2:
            return abs(self.swap_short)
        return 0.0


class AccountManager:
    def __init__(self, connector: MT5Connector) -> None:
        self.connector = connector

    def snapshot(self) -> AccountSnapshot:
        raw: Any = self.connector.account_raw()
        return AccountSnapshot(
            login=raw.login,
            server=raw.server,
            currency=raw.currency,
            balance=float(raw.balance),
            equity=float(raw.equity),
            profit=float(raw.profit),
            margin=float(raw.margin),
            margin_free=float(raw.margin_free),
            leverage=int(raw.leverage),
            trade_mode=int(raw.trade_mode),
            trade_allowed=bool(raw.trade_allowed),
            name=raw.name,
            company=raw.company,
        )

    def symbol_spec(self, symbol: str) -> SymbolSpec:
        self.connector.require_connection()
        raw: Any = mt5.symbol_info(symbol)
        if raw is None:
            raise MT5ConnectionError(f"Symbol {symbol} is not available ({self.connector.last_error()})")
        spec = SymbolSpec(
            symbol=raw.name,
            digits=int(raw.digits),
            point=float(raw.point),
            spread_points=int(raw.spread),
            contract_size=float(raw.trade_contract_size),
            tick_size=float(raw.trade_tick_size),
            tick_value=float(raw.trade_tick_value),
            volume_min=float(raw.volume_min),
            volume_max=float(raw.volume_max),
            volume_step=float(raw.volume_step),
            profit_currency=raw.currency_profit,
            stops_level_points=int(raw.trade_stops_level),
            trade_mode=int(raw.trade_mode),
            swap_mode=int(getattr(raw, "swap_mode", 0)),
            swap_long=float(getattr(raw, "swap_long", 0.0)),
            swap_short=float(getattr(raw, "swap_short", 0.0)),
        )
        logger.info(
            "Symbol %s: digits=%s spread_points=%s tick_size=%s tick_value=%.6f "
            "swap_long=%.2f swap_short=%.2f",
            spec.symbol,
            spec.digits,
            spec.spread_points,
            spec.tick_size,
            spec.tick_value,
            spec.swap_long_cost_per_lot,
            spec.swap_short_cost_per_lot,
        )
        return spec

    def require_tradeable_symbol(self, symbol: str) -> SymbolSpec:
        spec = self.symbol_spec(symbol)
        if not spec.is_tradeable:
            raise MT5ConnectionError(f"Symbol {symbol} is not tradeable (mode={spec.trade_mode})")
        return spec

    def open_position_count(self, symbol: str | None = None) -> int:
        self.connector.require_connection()
        positions = mt5.positions_get(symbol=symbol) if symbol else mt5.positions_get()
        if positions is None:
            if mt5.last_error()[0] != 1:
                raise MT5ConnectionError(
                    f"Cannot read open positions ({self.connector.last_error()})"
                )
            return 0
        return len(positions)
