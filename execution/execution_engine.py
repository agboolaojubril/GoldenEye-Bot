from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import MetaTrader5 as mt5
from sqlalchemy.exc import SQLAlchemyError

from config.settings import Settings
from connection.account_manager import SymbolSpec
from connection.mt5_connector import MT5Connector
from config.logging_config import get_logger
from execution.models import ExecutionDecision, OrderRequest, PositionState
from execution.order_validator import OrderValidator
from execution.position_manager import PositionManager
from intelligence.models import Direction
from monitoring.emergency_stop import EmergencyStopStore
from risk.models import ApprovedTrade
from storage.database import session_factory

logger = get_logger(__name__)


@dataclass(frozen=True)
class ExecutionContext:
    dry_run: bool = True
    market_open: bool = True
    emergency_stop: bool = False


class ExecutionEngine:
    def __init__(
        self,
        connector: MT5Connector,
        settings: Settings,
        emergency_stop_store: EmergencyStopStore | None = None,
    ) -> None:
        self.connector = connector
        self.settings = settings
        self.validator = OrderValidator()
        self.positions = PositionManager(connector)
        self.emergency_stop = emergency_stop_store or EmergencyStopStore(session_factory())

    def execute_approved(
        self,
        approved_trades: tuple[ApprovedTrade, ...],
        spec: SymbolSpec,
        context: ExecutionContext,
    ) -> tuple[ExecutionDecision, ...]:
        decisions: list[ExecutionDecision] = []
        for trade in approved_trades:
            request = self._build_request(trade)
            decisions.append(self.execute_request(request, spec, context))
        return tuple(decisions)

    def execute_request(
        self,
        request: OrderRequest,
        spec: SymbolSpec,
        context: ExecutionContext,
    ) -> ExecutionDecision:
        validation = self.validator.validate(request, spec, market_open=context.market_open)
        if not validation.ok:
            return ExecutionDecision(
                request=request,
                validation=validation,
                dry_run=context.dry_run,
                sent=False,
                order_ticket=None,
                retcode=None,
                comment="validation_failed",
                reasons=validation.errors,
            )

        reasons: list[str] = []
        if context.emergency_stop:
            reasons.append("emergency_stop_active")
        else:
            try:
                if self.emergency_stop.is_active():
                    reasons.append("emergency_stop_active")
            except SQLAlchemyError:
                logger.exception("Cannot read emergency-stop state; blocking order")
                reasons.append("emergency_stop_status_unavailable")
        if not self.settings.orders_permitted:
            reasons.append("orders_not_permitted_by_mode")
        if context.dry_run:
            reasons.append("dry_run_enabled")

        if reasons:
            return ExecutionDecision(
                request=request,
                validation=validation,
                dry_run=context.dry_run,
                sent=False,
                order_ticket=None,
                retcode=None,
                comment="order_not_sent",
                reasons=tuple(reasons),
            )

        if not self.settings.core.demo_authorized:
            return ExecutionDecision(
                request=request,
                validation=validation,
                dry_run=context.dry_run,
                sent=False,
                order_ticket=None,
                retcode=None,
                comment="demo_not_authorized",
                reasons=("DEMO_AUTHORIZED=false",),
            )

        self.connector.require_connection()
        payload = self._order_payload(request, validation)
        result: Any = mt5.order_send(payload)
        if result is None:
            return ExecutionDecision(
                request=request,
                validation=validation,
                dry_run=False,
                sent=False,
                order_ticket=None,
                retcode=None,
                comment=f"order_send_failed:{self.connector.last_error()}",
                reasons=("mt5_order_send_failed",),
            )

        retcode = int(result.retcode)
        sent = retcode == mt5.TRADE_RETCODE_DONE
        comment = str(result.comment)
        return ExecutionDecision(
            request=request,
            validation=validation,
            dry_run=False,
            sent=sent,
            order_ticket=int(result.order) if getattr(result, "order", 0) else None,
            retcode=retcode,
            comment=comment,
            reasons=() if sent else (f"retcode_{retcode}",),
        )

    def open_positions(self, symbol: str | None = None) -> tuple[PositionState, ...]:
        return self.positions.positions(symbol)

    @staticmethod
    def _build_request(trade: ApprovedTrade) -> OrderRequest:
        proposal = trade.proposal
        return OrderRequest(
            symbol=proposal.symbol,
            direction=proposal.direction,
            lot_size=trade.lot_size,
            entry=proposal.entry,
            stop_loss=proposal.stop_loss,
            take_profit=proposal.take_profit,
        )

    @staticmethod
    def _order_payload(request: OrderRequest, validation) -> dict[str, Any]:
        order_type = mt5.ORDER_TYPE_BUY if request.direction is Direction.BULLISH else mt5.ORDER_TYPE_SELL
        return {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": request.symbol,
            "volume": validation.normalized_volume,
            "type": order_type,
            "price": validation.normalized_entry,
            "sl": validation.normalized_stop_loss,
            "tp": validation.normalized_take_profit,
            "deviation": request.deviation_points,
            "magic": 810081,
            "comment": request.comment,
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }
