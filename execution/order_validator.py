from __future__ import annotations

import math

from connection.account_manager import SymbolSpec
from execution.models import OrderRequest, ValidationResult
from intelligence.models import Direction


def _normalize_price(price: float, digits: int) -> float:
    return round(price, digits)


def _normalize_volume(volume: float, step: float) -> float:
    if step <= 0:
        return 0.0
    steps = math.floor((volume / step) + 1e-9)
    return round(steps * step, 12)


class OrderValidator:
    def validate(
        self,
        request: OrderRequest,
        spec: SymbolSpec,
        *,
        market_open: bool = True,
    ) -> ValidationResult:
        errors: list[str] = []
        if request.symbol != spec.symbol:
            errors.append("symbol_mismatch")
        if not spec.is_tradeable:
            errors.append("symbol_not_tradeable")
        if not market_open:
            errors.append("market_closed")
        if request.lot_size <= 0:
            errors.append("invalid_volume")
        if request.entry <= 0:
            errors.append("invalid_entry")
        if request.stop_loss <= 0:
            errors.append("missing_stop_loss")
        if request.take_profit <= 0:
            errors.append("missing_take_profit")

        volume = _normalize_volume(request.lot_size, spec.volume_step)
        if spec.volume_step > 0 and abs(volume - request.lot_size) > 1e-9:
            errors.append("volume_not_on_step")
        if volume < spec.volume_min:
            errors.append("volume_below_minimum")
        if volume > spec.volume_max:
            errors.append("volume_above_maximum")

        entry = _normalize_price(request.entry, spec.digits)
        stop = _normalize_price(request.stop_loss, spec.digits)
        target = _normalize_price(request.take_profit, spec.digits)

        if request.direction is Direction.BULLISH:
            if stop >= entry:
                errors.append("invalid_bullish_stop")
            if target <= entry:
                errors.append("invalid_bullish_target")
        else:
            if stop <= entry:
                errors.append("invalid_bearish_stop")
            if target >= entry:
                errors.append("invalid_bearish_target")

        min_distance = spec.stops_level_points * spec.point
        if min_distance > 0:
            if abs(entry - stop) < min_distance:
                errors.append("stop_too_close")
            if abs(target - entry) < min_distance:
                errors.append("target_too_close")

        if errors:
            return ValidationResult(ok=False, errors=tuple(dict.fromkeys(errors)))
        return ValidationResult(
            ok=True,
            errors=(),
            normalized_entry=entry,
            normalized_stop_loss=stop,
            normalized_take_profit=target,
            normalized_volume=volume,
        )
