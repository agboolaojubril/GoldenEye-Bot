from __future__ import annotations

from dataclasses import dataclass

from connection.market_data import Candle


@dataclass(frozen=True)
class BidAskCandle:
    time: int
    bid_open: float
    bid_high: float
    bid_low: float
    bid_close: float
    ask_open: float
    ask_high: float
    ask_low: float
    ask_close: float
    spread_points: int

    @property
    def spread_price(self) -> float:
        return self.ask_open - self.bid_open


def bid_ask_series(
    candles: tuple[Candle, ...],
    point: float,
    minimum_spread_points: int = 0,
) -> tuple[BidAskCandle, ...]:
    if point <= 0:
        raise ValueError("point must be positive")
    series: list[BidAskCandle] = []
    for candle in candles:
        spread_points = max(candle.spread_points, minimum_spread_points)
        spread = spread_points * point
        series.append(
            BidAskCandle(
                time=candle.time,
                bid_open=candle.open,
                bid_high=candle.high,
                bid_low=candle.low,
                bid_close=candle.close,
                ask_open=candle.open + spread,
                ask_high=candle.high + spread,
                ask_low=candle.low + spread,
                ask_close=candle.close + spread,
                spread_points=spread_points,
            )
        )
    return tuple(series)


def entry_quote(
    direction: str,
    bar: BidAskCandle,
    slippage_points: float,
    point: float,
) -> tuple[float, float, float]:
    slip = max(0.0, slippage_points) * point
    if direction == "BULLISH":
        return bar.ask_open + slip, bar.bid_open, bar.ask_open
    return bar.bid_open - slip, bar.bid_open, bar.ask_open


def exit_quote(
    direction: str,
    bar: BidAskCandle,
    stop_loss: float,
    take_profit: float,
    slippage_points: float,
    point: float,
) -> tuple[float, float, float, str] | None:
    slip = max(0.0, slippage_points) * point
    if direction == "BULLISH":
        stop_hit = bar.bid_low <= stop_loss
        target_hit = bar.bid_high >= take_profit
        if stop_hit:
            raw, reason = min(bar.bid_open, stop_loss), "stop_loss"
        elif target_hit:
            raw, reason = max(bar.bid_open, take_profit), "take_profit"
        else:
            return None
        return raw - slip, raw, raw + bar.spread_price, reason

    stop_hit = bar.ask_high >= stop_loss
    target_hit = bar.ask_low <= take_profit
    if stop_hit:
        raw, reason = max(bar.ask_open, stop_loss), "stop_loss"
    elif target_hit:
        raw, reason = min(bar.ask_open, take_profit), "take_profit"
    else:
        return None
    return raw + slip, raw - bar.spread_price, raw, reason


def end_of_data_quote(
    direction: str,
    bar: BidAskCandle,
    slippage_points: float,
    point: float,
) -> tuple[float, float, float]:
    slip = max(0.0, slippage_points) * point
    if direction == "BULLISH":
        return bar.bid_close - slip, bar.bid_close, bar.ask_close
    return bar.ask_close + slip, bar.bid_close, bar.ask_close
