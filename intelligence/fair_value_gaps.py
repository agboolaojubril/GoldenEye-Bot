from __future__ import annotations

from connection.market_data import Candle
from intelligence.models import Direction, FairValueGap


def detect_fvgs(candles: tuple[Candle, ...]) -> tuple[FairValueGap, ...]:
    gaps: list[FairValueGap] = []
    for index in range(2, len(candles)):
        first = candles[index - 2]
        third = candles[index]
        if third.low > first.high:
            gaps.append(
                FairValueGap(
                    direction=Direction.BULLISH,
                    index=index,
                    time=third.time,
                    top=third.low,
                    bottom=first.high,
                    mitigated=False,
                    mitigation_index=None,
                )
            )
        elif third.high < first.low:
            gaps.append(
                FairValueGap(
                    direction=Direction.BEARISH,
                    index=index,
                    time=third.time,
                    top=first.low,
                    bottom=third.high,
                    mitigated=False,
                    mitigation_index=None,
                )
            )

    resolved: list[FairValueGap] = []
    for gap in gaps:
        mitigation_index = None
        for index in range(gap.index + 1, len(candles)):
            candle = candles[index]
            filled = (
                candle.low <= gap.bottom
                if gap.direction is Direction.BULLISH
                else candle.high >= gap.top
            )
            if filled:
                mitigation_index = index
                break
        resolved.append(
            FairValueGap(
                direction=gap.direction,
                index=gap.index,
                time=gap.time,
                top=gap.top,
                bottom=gap.bottom,
                mitigated=mitigation_index is not None,
                mitigation_index=mitigation_index,
            )
        )
    return tuple(resolved)


def unmitigated_fvgs(gaps: tuple[FairValueGap, ...]) -> tuple[FairValueGap, ...]:
    return tuple(gap for gap in gaps if not gap.mitigated)
