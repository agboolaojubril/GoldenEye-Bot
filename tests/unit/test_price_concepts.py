from __future__ import annotations

from intelligence.displacement import detect_displacements
from intelligence.fair_value_gaps import detect_fvgs, unmitigated_fvgs
from intelligence.models import Direction
from intelligence.order_blocks import detect_order_blocks
from tests.intelligence_helpers import make_candle


def gap_and_displacement_series() -> tuple:
    return (
        make_candle(0, high=100.0, low=98.0, open_price=98.5, close=99.5),
        make_candle(1, high=101.0, low=99.0, open_price=100.4, close=99.4),
        make_candle(2, high=104.0, low=100.5, open_price=100.5, close=103.8),
        make_candle(3, high=101.0, low=99.8, open_price=99.9, close=100.4),
    )


def test_bullish_fvg_is_detected_and_mitigated() -> None:
    gaps = detect_fvgs(gap_and_displacement_series())
    assert len(gaps) == 1
    assert gaps[0].direction is Direction.BULLISH
    assert gaps[0].bottom == 100.0
    assert gaps[0].top == 100.5
    assert gaps[0].mitigated is True
    assert gaps[0].mitigation_index == 3
    assert unmitigated_fvgs(gaps) == ()


def test_bearish_fvg_is_detected() -> None:
    candles = (
        make_candle(0, high=104.0, low=102.0, open_price=102.5, close=103.5),
        make_candle(1, high=103.0, low=101.0, open_price=103.0, close=101.5),
        make_candle(2, high=100.0, low=98.0, open_price=100.0, close=98.5),
    )
    gaps = detect_fvgs(candles)
    assert len(gaps) == 1
    assert gaps[0].direction is Direction.BEARISH
    assert gaps[0].top == 102.0
    assert gaps[0].bottom == 100.0


def test_displacement_requires_large_body_and_close_near_extreme() -> None:
    atr = (1.0, 1.0, 1.0, 1.0)
    displacements = detect_displacements(gap_and_displacement_series(), atr)
    assert len(displacements) == 1
    assert displacements[0].direction is Direction.BULLISH
    assert displacements[0].index == 2
    assert displacements[0].atr_ratio > 1.5
    assert displacements[0].close_position < 0.25


def test_order_block_uses_opposing_origin_candle() -> None:
    candles = gap_and_displacement_series()
    displacements = detect_displacements(candles, (1.0,) * len(candles))
    blocks = detect_order_blocks(candles, displacements)
    assert len(blocks) == 1
    assert blocks[0].direction is Direction.BULLISH
    assert blocks[0].index == 1
    assert blocks[0].bottom == 99.0
    assert blocks[0].top == 101.0
    assert blocks[0].mitigated is False
