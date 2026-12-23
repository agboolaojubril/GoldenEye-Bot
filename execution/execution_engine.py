from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from typing import Any

import MetaTrader5 as mt5
from sqlalchemy.exc import SQLAlchemyError

from config.logging_config import get_logger
from config.settings import Settings
from connection.account_manager import SymbolSpec
from connection.mt5_connector import MT5Connector
from execution.models import ExecutionDecision, OrderRequest, PositionState, ValidationResult
from execution.order_validator import OrderValidator
from execution.position_manager import PositionManager
from intelligence.models import Direction
from monitoring.emergency_stop import EmergencyStopStore
from risk.models import ApprovedTrade
from storage.database import session_factory
from storage.trade_journal import JournalEvent, TradeJournal

logger = get_logger(__name__)


@dataclass(frozen=True)
class ExecutionContext:
    dry_run: bool = True
    market_open: bool = True
    emergency_stop: bool = False


def client_order_tag(order_key: str) -> str:
    return "GE:" + hashlib.sha256(order_key.encode("utf-8")).hexdigest()[:10]


class ExecutionEngine:
    def __init__(
        self,
        connector: MT5Connector,
        settings: Settings,
        emergency_stop_store: EmergencyStopStore | None = None,
        journal: TradeJournal | None = None,
    ) -> None:
        self.connector = connector
        self.settings = settings
        self.validator = OrderValidator()
        self.positions = PositionManager(connector)
        self.emergency_stop = emergency_stop_store or EmergencyStopStore(session_factory())
        self.journal = journal or TradeJournal(session_factory())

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
        *,
        idempotency_key: str | None = None,
    ) -> ExecutionDecision:
        order_key = idempotency_key or request.client_order_id or None
        if order_key:
            blocked = self._idempotency_blocked(order_key, request)
            if blocked is not None:
                return blocked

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
        payload = self._order_payload(request, validation, order_key)
        if order_key and not self._claim_dispatch(order_key, request, validation, payload):
            return ExecutionDecision(
                request=request,
                validation=validation,
                dry_run=False,
                sent=False,
                order_ticket=None,
                retcode=None,
                comment="duplicate_order_suppressed",
                reasons=("duplicate_order_suppressed",),
            )

        try:
            result: Any = mt5.order_send(payload)
        except Exception as error:
            self._record_result(order_key, request, validation, False, None, None, None, None, None,
                                f"order_send_exception:{type(error).__name__}", ("mt5_order_send_failed",))
            raise

        if result is None:
            comment = f"order_send_failed:{self.connector.last_error()}"
            self._record_result(order_key, request, validation, False, None, None, None, None, None,
                                comment, ("mt5_order_send_failed",))
            return ExecutionDecision(
                request=request,
                validation=validation,
                dry_run=False,
                sent=False,
                order_ticket=None,
                retcode=None,
                comment=comment,
                reasons=("mt5_order_send_failed",),
            )

        retcode = int(result.retcode)
        sent = retcode == mt5.TRADE_RETCODE_DONE
        comment = str(result.comment)
        ticket = int(result.order) if getattr(result, "order", 0) else None
        deal = int(result.deal) if getattr(result, "deal", 0) else None
        filled_price = float(result.price) if getattr(result, "price", 0) else None
        slippage = self._slippage_points(request, validation.normalized_entry, filled_price, spec.point)
        reasons: tuple[str, ...] = () if sent else (f"retcode_{retcode}",)
        if slippage is not None and slippage > request.deviation_points:
            reasons = (*reasons, "slippage_exceeded_deviation")
        self._record_result(
            order_key, request, validation, sent, ticket, retcode, deal, filled_price, slippage,
            comment, reasons,
        )
        return ExecutionDecision(
            request=request,
            validation=validation,
            dry_run=False,
            sent=sent,
            order_ticket=ticket,
            retcode=retcode,
            comment=comment,
            reasons=reasons,
            deal_ticket=deal,
            filled_price=filled_price,
            slippage_points=slippage,
        )

    def open_positions(self, symbol: str | None = None) -> tuple[PositionState, ...]:
        return self.positions.positions(symbol)

    def _idempotency_blocked(self, order_key: str, request: OrderRequest) -> ExecutionDecision | None:
        for suffix in ("order-result:", "order-dispatch:"):
            if self.journal.event_by_key(suffix + order_key) is not None:
                return ExecutionDecision(
                    request=request,
                    validation=ValidationResult(ok=False, errors=("duplicate_order_suppressed",)),
                    dry_run=False,
                    sent=False,
                    order_ticket=None,
                    retcode=None,
                    comment="duplicate_order_suppressed",
                    reasons=("duplicate_order_suppressed",),
                )
        return None

    def _claim_dispatch(self, order_key: str, request: OrderRequest, validation, payload: dict[str, Any]) -> bool:
        event = JournalEvent(
            event_key=f"order-dispatch:{order_key}",
            event_type="order_dispatch",
            event_time=int(time.time()),
            symbol=request.symbol,
            direction=request.direction.value,
            status="dispatching",
            volume=validation.normalized_volume,
            entry=validation.normalized_entry,
            stop_loss=validation.normalized_stop_loss,
            take_profit=validation.normalized_take_profit,
            details={
                "idempotency_key": order_key,
                "client_order_id": str(payload["comment"]),
                "deviation_points": request.deviation_points,
            },
        )
        return self.journal.record(event)

    def _record_result(
        self,
        order_key: str | None,
        request: OrderRequest,
        validation,
        sent: bool,
        ticket: int | None,
        retcode: int | None,
        deal: int | None,
        filled_price: float | None,
        slippage: float | None,
        comment: str,
        reasons: tuple[str, ...],
    ) -> None:
        if not order_key:
            return
        self.journal.record(
            JournalEvent(
                event_key=f"order-result:{order_key}",
                event_type="order_result",
                event_time=int(time.time()),
                symbol=request.symbol,
                direction=request.direction.value,
                status="sent" if sent else "not_sent",
                ticket=ticket,
                volume=validation.normalized_volume,
                entry=filled_price or validation.normalized_entry,
                stop_loss=validation.normalized_stop_loss,
                take_profit=validation.normalized_take_profit,
                details={
                    "idempotency_key": order_key,
                    "retcode": retcode,
                    "comment": comment,
                    "deal_ticket": deal,
                    "filled_price": filled_price,
                    "slippage_points": slippage,
                    "reasons": list(reasons),
                },
            )
        )

    @staticmethod
    def _slippage_points(request: OrderRequest, expected: float | None, filled: float | None, point: float) -> float | None:
        if expected is None or filled is None or point <= 0:
            return None
        adverse = filled - expected if request.direction is Direction.BULLISH else expected - filled
        return round(adverse / point, 2)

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
    def _order_payload(request: OrderRequest, validation, order_key: str | None = None) -> dict[str, Any]:
        order_type = mt5.ORDER_TYPE_BUY if request.direction is Direction.BULLISH else mt5.ORDER_TYPE_SELL
        comment = request.comment
        if order_key:
            comment = client_order_tag(order_key)
        elif request.client_order_id:
            comment = client_order_tag(request.client_order_id)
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
            "comment": comment,
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }
