from __future__ import annotations

import time
from dataclasses import dataclass

from config.strategy_config import DEFAULT_STRATEGY_CONFIG, StrategyConfig
from intelligence.fair_value_gaps import unmitigated_fvgs
from intelligence.models import (
    Direction,
    IntelligenceReport,
    SweepKind,
    TradingSession,
    TrendDirection,
)
from intelligence.session_behaviour import session_for_time
from intelligence.setup_scoring import score_setup
from strategy.icc_amd import evaluate_icc_amd
from strategy.models import RejectedSetup, SetupProposal, StrategyResult


@dataclass(frozen=True)
class StrategyContext:
    price: float | None = None
    spread_points: int = 0
    server_time: int | None = None
    session: TradingSession | None = None
    market_open: bool = True


@dataclass(frozen=True)
class _DirectionOutcome:
    proposal: SetupProposal | None
    rejection: RejectedSetup | None


class StrategyEngine:
    def __init__(self, config: StrategyConfig = DEFAULT_STRATEGY_CONFIG) -> None:
        self.config = config

    def evaluate(self, report: IntelligenceReport, context: StrategyContext) -> StrategyResult:
        outcomes = [
            self._evaluate_direction(report, context, Direction.BULLISH),
            self._evaluate_direction(report, context, Direction.BEARISH),
        ]
        proposals = [item.proposal for item in outcomes if item.proposal is not None]
        rejected = [item.rejection for item in outcomes if item.rejection is not None]

        if len(proposals) == 2:
            winner = max(proposals, key=lambda proposal: proposal.score)
            loser = next(proposal for proposal in proposals if proposal is not winner)
            proposals = [winner]
            rejected.append(
                RejectedSetup(
                    symbol=report.symbol,
                    direction=loser.direction,
                    score=loser.score,
                    reasons=("opposing_setup_had_higher_score",),
                    created_at=self._created_at(context, report),
                )
            )

        return StrategyResult(
            symbol=report.symbol,
            proposals=tuple(proposals),
            rejected=tuple(rejected),
        )

    def _evaluate_direction(
        self, report: IntelligenceReport, context: StrategyContext, direction: Direction
    ) -> _DirectionOutcome:
        created_at = self._created_at(context, report)
        if direction is Direction.BULLISH and not self.config.allow_long:
            return self._reject(report, direction, 0, ("long_trades_disabled",), created_at)
        if direction is Direction.BEARISH and not self.config.allow_short:
            return self._reject(report, direction, 0, ("short_trades_disabled",), created_at)

        setup = report.timeframes[self.config.setup_timeframe]
        bias = self._higher_bias(report)
        if bias.value != direction.value:
            return self._reject(report, direction, 0, ("higher_timeframe_conflict",), created_at)

        session = context.session or session_for_time(
            context.server_time if context.server_time is not None else setup.candles[-1].time
        )
        if session.value not in self.config.allowed_sessions:
            return self._reject(report, direction, 0, ("session_not_allowed",), created_at)
        if not context.market_open:
            return self._reject(report, direction, 0, ("market_closed",), created_at)
        if context.spread_points > self.config.maximum_spread_points:
            return self._reject(report, direction, 0, ("spread_too_wide",), created_at)
        if (
            self.config.reject_high_volatility
            and setup.volatility.regime.value == "HIGH"
        ):
            return self._reject(report, direction, 0, ("volatility_too_high",), created_at)

        entry = context.price if context.price is not None else setup.candles[-1].close
        if entry <= 0:
            return self._reject(report, direction, 0, ("invalid_entry_price",), created_at)

        desired_sweep = (
            SweepKind.SELL_SIDE if direction is Direction.BULLISH else SweepKind.BUY_SIDE
        )
        sweeps = [sweep for sweep in setup.sweeps if sweep.kind is desired_sweep]
        structures = [
            event
            for event in setup.structure
            if event.direction is direction
        ][-self.config.structure_lookback :]
        displacements = [item for item in setup.displacements if item.direction is direction]
        fvgs = [gap for gap in unmitigated_fvgs(setup.fair_value_gaps) if gap.direction is direction]
        order_blocks = [
            block
            for block in setup.order_blocks
            if block.direction is direction and not block.mitigated
        ]

        m15 = report.timeframes[self.config.entry_timeframes[0]]
        m5 = report.timeframes[self.config.entry_timeframes[1]]
        lower_confirmation = m15.trend.direction.value == direction.value and any(
            event.direction is direction for event in m15.structure
        )
        entry_refinement = any(
            gap.direction is direction for gap in unmitigated_fvgs(m5.fair_value_gaps)
        )

        atr = setup.volatility.latest_atr
        stop_candidates = self._stop_candidates(direction, entry, setup, fvgs, order_blocks)
        if not stop_candidates:
            return self._reject(report, direction, 0, ("no_valid_stop_location",), created_at)
        minimum_distance = self.config.minimum_stop_atr * atr if atr > 0 else 0.0
        stop_price, stop_basis = self._choose_stop(
            direction, entry, stop_candidates, minimum_distance
        )
        if stop_basis == "stop_below_noise":
            return self._reject(report, direction, 0, ("stop_too_close_to_entry",), created_at)

        risk = abs(entry - stop_price)
        if risk <= 0:
            return self._reject(report, direction, 0, ("invalid_stop_distance",), created_at)

        area_candidates = self._area_candidates(direction, entry, fvgs, order_blocks)
        if area_candidates and atr > 0:
            nearest_area = min(area_candidates, key=lambda item: abs(item[0] - entry))[0]
            extension = abs(entry - nearest_area) / atr
            if extension > self.config.maximum_entry_extension_atr:
                return self._reject(report, direction, 0, ("price_moved_too_far",), created_at)

        target_price, target_basis, risk_reward = self._target(
            direction, entry, risk, report, setup
        )
        breakdown = score_setup(
            higher_timeframe_aligned=bias.value == direction.value,
            liquidity_sweep=bool(sweeps),
            structure_confirmation=bool(structures),
            displacement_confirmation=bool(displacements),
            retracement_area=bool(fvgs or order_blocks),
            lower_timeframe_confirmation=lower_confirmation,
            entry_refinement=entry_refinement,
            risk_reward_ok=risk_reward >= self.config.minimum_risk_reward,
        )
        if breakdown.score < self.config.minimum_setup_score:
            return self._reject(report, direction, breakdown.score, breakdown.missing, created_at)
        if len(breakdown.confirmations) < self.config.minimum_confirmations:
            return self._reject(
                report, direction, breakdown.score, ("insufficient_confirmations",), created_at
            )

        sequence = evaluate_icc_amd(report, direction, entry, self.config)
        if not sequence.complete:
            return self._reject(
                report,
                direction,
                breakdown.score,
                ("icc_sequence_incomplete", *sequence.reasons),
                created_at,
            )

        proposal = SetupProposal(
            symbol=report.symbol,
            direction=direction,
            score=breakdown.score,
            confirmations=breakdown.confirmations,
            higher_timeframe_bias=bias,
            setup_timeframe=self.config.setup_timeframe,
            entry_timeframe=self.config.entry_timeframes[1],
            entry=entry,
            stop_loss=stop_price,
            take_profit=target_price,
            risk_reward=risk_reward,
            stop_basis=stop_basis,
            target_basis=target_basis,
            setup_time=setup.candles[-1].time,
            market_structure=self._describe_structure(structures),
            liquidity_conditions=(
                f"sweeps={len(sweeps)} equal_levels={len(setup.equal_levels)} "
                f"higher_levels={len(report.higher_timeframe_levels)}"
            ),
            fvg_info=f"unmitigated={len(fvgs)} order_blocks={len(order_blocks)}",
            session=session.value,
            spread_points=context.spread_points,
            volatility_regime=setup.volatility.regime.value,
            icc_phase=sequence.phase.value,
            amd_phase=sequence.amd_phase.value,
            entry_model=sequence.entry_model,
        )
        return _DirectionOutcome(proposal=proposal, rejection=None)

    def _higher_bias(self, report: IntelligenceReport) -> TrendDirection:
        d1 = report.timeframes[self.config.higher_timeframes[0]].trend.direction
        h4 = report.timeframes[self.config.higher_timeframes[1]].trend.direction
        if d1 is h4:
            return d1
        if d1 is TrendDirection.RANGING:
            return h4
        if h4 is TrendDirection.RANGING:
            return d1
        return TrendDirection.RANGING

    @staticmethod
    def _reject(
        report: IntelligenceReport,
        direction: Direction,
        score: int,
        reasons: tuple[str, ...],
        created_at: int,
    ) -> _DirectionOutcome:
        return _DirectionOutcome(
            proposal=None,
            rejection=RejectedSetup(
                symbol=report.symbol,
                direction=direction,
                score=score,
                reasons=reasons,
                created_at=created_at,
            ),
        )

    @staticmethod
    def _stop_candidates(direction, entry, setup, fvgs, order_blocks) -> tuple[tuple[float, str], ...]:
        candidates: list[tuple[float, str]] = []
        if direction is Direction.BULLISH:
            candidates.extend(
                (point.price, f"swing_low@{point.time}")
                for point in setup.trend.swing_lows
                if point.price < entry
            )
            candidates.extend((gap.bottom, f"fvg@{gap.time}") for gap in fvgs if gap.bottom < entry)
            candidates.extend(
                (block.bottom, f"order_block@{block.time}")
                for block in order_blocks
                if block.bottom < entry
            )
        else:
            candidates.extend(
                (point.price, f"swing_high@{point.time}")
                for point in setup.trend.swing_highs
                if point.price > entry
            )
            candidates.extend((gap.top, f"fvg@{gap.time}") for gap in fvgs if gap.top > entry)
            candidates.extend(
                (block.top, f"order_block@{block.time}")
                for block in order_blocks
                if block.top > entry
            )
        return tuple(candidates)

    @staticmethod
    def _choose_stop(
        direction, entry, candidates, minimum_distance: float = 0.0
    ) -> tuple[float, str]:
        if direction is Direction.BULLISH:
            valid = [item for item in candidates if entry - item[0] >= minimum_distance]
            if not valid:
                return (entry, "stop_below_noise")
            return max(valid, key=lambda item: item[0])
        valid = [item for item in candidates if item[0] - entry >= minimum_distance]
        if not valid:
            return (entry, "stop_below_noise")
        return min(valid, key=lambda item: item[0])

    @staticmethod
    def _area_candidates(direction, entry, fvgs, order_blocks) -> tuple[tuple[float, str], ...]:
        if direction is Direction.BULLISH:
            return tuple(
                (price, label)
                for price, label in [(gap.bottom, "fvg") for gap in fvgs]
                + [(block.bottom, "order_block") for block in order_blocks]
                if price < entry
            )
        return tuple(
            (price, label)
            for price, label in [(gap.top, "fvg") for gap in fvgs]
            + [(block.top, "order_block") for block in order_blocks]
            if price > entry
        )

    def _target(
        self,
        direction: Direction,
        entry: float,
        risk: float,
        report: IntelligenceReport,
        setup,
    ) -> tuple[float, str, float]:
        levels = setup.equal_levels + report.higher_timeframe_levels
        if direction is Direction.BULLISH:
            candidates = [level.price for level in levels if level.price - entry >= self.config.minimum_risk_reward * risk]
            if candidates:
                target = min(candidates)
                return target, "liquidity_level", (target - entry) / risk
            target = entry + self.config.minimum_risk_reward * risk
            return target, "risk_multiple", self.config.minimum_risk_reward
        candidates = [level.price for level in levels if entry - level.price >= self.config.minimum_risk_reward * risk]
        if candidates:
            target = max(candidates)
            return target, "liquidity_level", (entry - target) / risk
        target = entry - self.config.minimum_risk_reward * risk
        return target, "risk_multiple", self.config.minimum_risk_reward

    @staticmethod
    def _describe_structure(structures) -> str:
        if not structures:
            return "none"
        return ", ".join(
            f"{event.kind.value}-{event.direction.value}@{event.level:.2f}"
            for event in structures[-3:]
        )

    @staticmethod
    def _created_at(context: StrategyContext, report: IntelligenceReport) -> int:
        if context.server_time is not None:
            return context.server_time
        latest = report.timeframes["H1"].candles[-1]
        return latest.time or int(time.time())
