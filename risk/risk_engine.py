from __future__ import annotations

import math

from config.risk_limits import DEFAULT_RISK_LIMITS, RiskLimits
from connection.account_manager import SymbolSpec
from risk.models import ApprovedTrade, RejectedTrade, RiskContext, RiskResult
from strategy.models import SetupProposal


class RiskEngine:
    def __init__(self, limits: RiskLimits = DEFAULT_RISK_LIMITS) -> None:
        self.limits = limits

    def evaluate(
        self,
        proposal: SetupProposal,
        context: RiskContext,
        symbol_spec: SymbolSpec,
    ) -> RiskResult:
        reasons: list[str] = []

        if context.emergency_stop:
            reasons.append("emergency_stop_active")
        if context.news_block_reasons:
            reasons.append("news_restriction_active")
            reasons.extend(context.news_block_reasons)
        if context.balance <= 0 or context.equity <= 0:
            reasons.append("invalid_account_equity")
        if context.open_positions >= self.limits.max_positions:
            reasons.append("maximum_positions_reached")
        if context.trades_today >= self.limits.max_trades_per_day:
            reasons.append("maximum_trades_per_day_reached")
        if context.consecutive_losses >= self.limits.max_consecutive_losses:
            reasons.append("consecutive_loss_limit_reached")

        if context.realized_pnl_today < 0:
            daily_loss = abs(context.realized_pnl_today)
            if daily_loss >= context.balance * self.limits.max_daily_loss:
                reasons.append("daily_loss_limit_reached")
        if context.realized_pnl_week < 0:
            weekly_loss = abs(context.realized_pnl_week)
            if weekly_loss >= context.balance * self.limits.max_weekly_loss:
                reasons.append("weekly_loss_limit_reached")

        if context.spread_points > self.limits.max_spread_points:
            reasons.append("spread_too_wide")

        if proposal.stop_loss <= 0:
            reasons.append("missing_stop_loss")
        elif proposal.direction.value == "BULLISH" and proposal.stop_loss >= proposal.entry:
            reasons.append("invalid_bullish_stop")
        elif proposal.direction.value == "BEARISH" and proposal.stop_loss <= proposal.entry:
            reasons.append("invalid_bearish_stop")
        if proposal.direction.value == "BULLISH" and proposal.take_profit <= proposal.entry:
            reasons.append("invalid_bullish_target")
        elif proposal.direction.value == "BEARISH" and proposal.take_profit >= proposal.entry:
            reasons.append("invalid_bearish_target")

        if proposal.entry <= 0:
            reasons.append("invalid_entry_price")
        if not symbol_spec.is_tradeable:
            reasons.append("symbol_not_tradeable")
        if symbol_spec.volume_min <= 0 or symbol_spec.volume_step <= 0:
            reasons.append("invalid_volume_constraints")
        if symbol_spec.tick_size <= 0 or symbol_spec.tick_value <= 0:
            reasons.append("invalid_tick_value")

        if reasons:
            return RiskResult(
                approved=(),
                rejected=(RejectedTrade(proposal=proposal, reasons=tuple(reasons)),),
            )

        stop_distance = abs(proposal.entry - proposal.stop_loss)
        if stop_distance <= 0:
            return RiskResult(
                approved=(),
                rejected=(RejectedTrade(proposal=proposal, reasons=("invalid_stop_distance",)),),
            )

        risk_amount = context.equity * self.limits.risk_per_trade
        risk_per_lot = (stop_distance / symbol_spec.tick_size) * symbol_spec.tick_value
        if risk_per_lot <= 0:
            return RiskResult(
                approved=(),
                rejected=(RejectedTrade(proposal=proposal, reasons=("invalid_risk_per_lot",)),),
            )

        raw_lots = risk_amount / risk_per_lot
        lot_size = self._floor_to_step(raw_lots, symbol_spec.volume_step)
        if lot_size < symbol_spec.volume_min:
            return RiskResult(
                approved=(),
                rejected=(
                    RejectedTrade(
                        proposal=proposal, reasons=("calculated_lot_below_minimum",)
                    ),
                ),
            )
        lot_size = min(lot_size, symbol_spec.volume_max)
        lot_size = self._floor_to_step(lot_size, symbol_spec.volume_step)

        if lot_size < symbol_spec.volume_min:
            return RiskResult(
                approved=(),
                rejected=(RejectedTrade(proposal=proposal, reasons=("calculated_lot_below_minimum",)),),
            )
        if (
            self.limits.max_exposure_lots is not None
            and lot_size > self.limits.max_exposure_lots
        ):
            lot_size = self._floor_to_step(
                self.limits.max_exposure_lots, symbol_spec.volume_step
            )

        if lot_size < symbol_spec.volume_min:
            return RiskResult(
                approved=(),
                rejected=(RejectedTrade(proposal=proposal, reasons=("exposure_limit_below_minimum",)),),
            )

        return RiskResult(
            approved=(
                ApprovedTrade(
                    proposal=proposal,
                    lot_size=lot_size,
                    risk_amount=risk_amount,
                    stop_distance=stop_distance,
                ),
            ),
            rejected=(),
        )

    @staticmethod
    def _floor_to_step(value: float, step: float) -> float:
        if step <= 0:
            return 0.0
        steps = math.floor((value / step) + 1e-9)
        result = steps * step
        return round(result, 12)
