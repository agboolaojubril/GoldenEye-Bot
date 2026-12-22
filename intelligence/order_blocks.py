from __future__ import annotations

from connection.market_data import Candle
from intelligence.models import Direction, Displacement, OrderBlock

DEFAULT_ORIGIN_LOOKBACK = 5


def detect_order_blocks(
    candles: tuple[Candle, ...],
    displacements: tuple[Displacement, ...],
    lookback: int = DEFAULT_ORIGIN_LOOKBACK,
) -> tuple[OrderBlock, ...]:
    blocks: list[OrderBlock] = []
    seen: set[tuple[int, Direction]] = set()
    for displacement in displacements:
        origin_index = None
        for index in range(displacement.index - 1, max(-1, displacement.index - lookback - 1), -1):
            candle = candles[index]
            opposing = (
                candle.close < candle.open
                if displacement.direction is Direction.BULLISH
                else candle.close > candle.open
            )
            if opposing:
                origin_index = index
                break
        if origin_index is None or (origin_index, displacement.direction) in seen:
            continue
        seen.add((origin_index, displacement.direction))
        origin = candles[origin_index]
        mitigation_index = None
        for index in range(origin_index + 1, len(candles)):
            candle = candles[index]
            invalidated = (
                candle.close < origin.low
                if displacement.direction is Direction.BULLISH
                else candle.close > origin.high
            )
            if invalidated:
                mitigation_index = index
                break
        blocks.append(
            OrderBlock(
                direction=displacement.direction,
                index=origin_index,
                time=origin.time,
                top=origin.high,
                bottom=origin.low,
                mitigated=mitigation_index is not None,
                mitigation_index=mitigation_index,
            )
        )
    return tuple(sorted(blocks, key=lambda block: block.index))
