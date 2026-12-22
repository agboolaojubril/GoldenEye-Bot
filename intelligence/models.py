from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum

from connection.market_data import Candle


class Direction(str, Enum):
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"


class TrendDirection(str, Enum):
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    RANGING = "RANGING"


class SwingKind(str, Enum):
    HIGH = "HIGH"
    LOW = "LOW"


class StructureKind(str, Enum):
    BOS = "BOS"
    CHOCH = "CHOCH"


class LiquidityKind(str, Enum):
    EQUAL_HIGHS = "EQUAL_HIGHS"
    EQUAL_LOWS = "EQUAL_LOWS"
    PREVIOUS_DAY_HIGH = "PREVIOUS_DAY_HIGH"
    PREVIOUS_DAY_LOW = "PREVIOUS_DAY_LOW"
    PREVIOUS_WEEK_HIGH = "PREVIOUS_WEEK_HIGH"
    PREVIOUS_WEEK_LOW = "PREVIOUS_WEEK_LOW"


class SweepKind(str, Enum):
    BUY_SIDE = "BUY_SIDE"
    SELL_SIDE = "SELL_SIDE"


class VolatilityRegime(str, Enum):
    LOW = "LOW"
    NORMAL = "NORMAL"
    HIGH = "HIGH"


class TradingSession(str, Enum):
    ASIA = "ASIA"
    LONDON = "LONDON"
    NEW_YORK = "NEW_YORK"
    CLOSED = "CLOSED"


@dataclass(frozen=True)
class SwingPoint:
    index: int
    time: int
    price: float
    kind: SwingKind

    @property
    def server_time(self) -> datetime:
        return datetime.fromtimestamp(self.time, tz=timezone.utc)


@dataclass(frozen=True)
class TrendSnapshot:
    direction: TrendDirection
    swing_highs: tuple[SwingPoint, ...]
    swing_lows: tuple[SwingPoint, ...]
    higher_highs: int
    lower_lows: int


@dataclass(frozen=True)
class StructureEvent:
    kind: StructureKind
    direction: Direction
    index: int
    time: int
    level: float
    level_time: int


@dataclass(frozen=True)
class LiquidityLevel:
    kind: LiquidityKind
    price: float
    touches: int
    indices: tuple[int, ...]
    time: int


@dataclass(frozen=True)
class SweepEvent:
    kind: SweepKind
    index: int
    time: int
    level: float
    source: LiquidityKind


@dataclass(frozen=True)
class FairValueGap:
    direction: Direction
    index: int
    time: int
    top: float
    bottom: float
    mitigated: bool
    mitigation_index: int | None


@dataclass(frozen=True)
class Displacement:
    direction: Direction
    index: int
    time: int
    body_range: float
    atr_ratio: float
    close_position: float


@dataclass(frozen=True)
class OrderBlock:
    direction: Direction
    index: int
    time: int
    top: float
    bottom: float
    mitigated: bool
    mitigation_index: int | None


@dataclass(frozen=True)
class VolatilitySnapshot:
    atr: tuple[float | None, ...]
    latest_atr: float
    regime: VolatilityRegime
    percentile: float


@dataclass(frozen=True)
class SessionStats:
    session: TradingSession
    candles: int
    total_range: float
    average_range: float
    bullish_candles: int
    bearish_candles: int
    net_range: float


@dataclass(frozen=True)
class TimeframeIntelligence:
    timeframe: str
    candles: tuple[Candle, ...]
    trend: TrendSnapshot
    structure: tuple[StructureEvent, ...]
    equal_levels: tuple[LiquidityLevel, ...]
    sweeps: tuple[SweepEvent, ...]
    fair_value_gaps: tuple[FairValueGap, ...]
    displacements: tuple[Displacement, ...]
    order_blocks: tuple[OrderBlock, ...]
    volatility: VolatilitySnapshot
    sessions: tuple[SessionStats, ...]


@dataclass(frozen=True)
class IntelligenceReport:
    symbol: str
    higher_timeframe_levels: tuple[LiquidityLevel, ...]
    timeframes: dict[str, TimeframeIntelligence]
