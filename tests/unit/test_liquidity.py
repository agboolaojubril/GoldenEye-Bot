from __future__ import annotations

import pytest

from intelligence.liquidity import (
    equal_levels_from_trend,
    find_equal_levels,
    previous_day_levels,
    previous_week_levels,
    sweep_events,
)
from intelligence.models import LiquidityKind, SweepKind, SwingKind, SwingPoint
from tests.intelligence_helpers import make_candle


def point(index: int, price: float, kind: SwingKind) -> SwingPoint:
    return SwingPoint(index, index * 300, price, kind)


def test_equal_highs_are_clustered() -> None:
    levels = find_equal_levels(
        (point(1, 100.0, SwingKind.HIGH), point(4, 100.02, SwingKind.HIGH)),
        LiquidityKind.EQUAL_HIGHS,
        0.05,
    )
    assert len(levels) == 1
    assert levels[0].touches == 2
    assert levels[0].price == pytest.approx(100.01)
    assert levels[0].indices == (1, 4)


def test_equal_levels_require_two_touches() -> None:
    levels = equal_levels_from_trend((point(1, 100.0, SwingKind.HIGH),), (), 0.05)
    assert levels == ()


def test_buy_side_sweep_is_detected() -> None:
    level = find_equal_levels(
        (point(1, 100.0, SwingKind.HIGH), point(4, 100.0, SwingKind.HIGH)),
        LiquidityKind.EQUAL_HIGHS,
        0.05,
    )[0]
    candles = (
        make_candle(0, high=99.0, low=98.0, open_price=98.5, close=99.0),
        make_candle(1, high=100.5, low=99.0, open_price=99.5, close=99.4),
    )
    sweeps = sweep_events(candles, (level,))
    assert len(sweeps) == 1
    assert sweeps[0].kind is SweepKind.BUY_SIDE
    assert sweeps[0].index == 1


def test_sell_side_sweep_is_detected() -> None:
    level = find_equal_levels(
        (point(1, 100.0, SwingKind.LOW), point(4, 100.0, SwingKind.LOW)),
        LiquidityKind.EQUAL_LOWS,
        0.05,
    )[0]
    candles = (
        make_candle(0, high=102.0, low=101.0, open_price=101.5, close=102.0),
        make_candle(1, high=101.0, low=99.5, open_price=100.5, close=100.8),
    )
    sweeps = sweep_events(candles, (level,))
    assert len(sweeps) == 1
    assert sweeps[0].kind is SweepKind.SELL_SIDE


def test_previous_day_levels_use_last_closed_daily_candle() -> None:
    candles = (
        make_candle(0, high=100.0, low=98.0, open_price=99.0, close=99.5),
        make_candle(1, high=103.0, low=99.0, open_price=99.5, close=102.0),
    )
    levels = previous_day_levels(candles)
    assert [level.kind for level in levels] == [
        LiquidityKind.PREVIOUS_DAY_HIGH,
        LiquidityKind.PREVIOUS_DAY_LOW,
    ]
    assert [level.price for level in levels] == [103.0, 99.0]


def test_previous_week_levels_use_completed_week() -> None:
    candles = tuple(
        make_candle(index, high=100 + index, low=90 + index, open_price=95 + index, close=99 + index, day=day)
        for index, day in enumerate([14, 15, 16, 17, 18, 21, 22])
    )
    levels = previous_week_levels(candles)
    assert len(levels) == 2
    assert levels[0].price == 104.0
    assert levels[1].price == 90.0
