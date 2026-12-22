from __future__ import annotations

from backtesting.models import DatasetPlan, SplitWindow, WalkForwardFold

_DEFAULT_FRACTIONS = (0.50, 0.25, 0.25)
_DEFAULT_EMBARGO_HOURS = 48


def build_dataset_plan(
    decision_times: tuple[int, ...],
    fractions: tuple[float, float, float] = _DEFAULT_FRACTIONS,
    embargo_hours: int = _DEFAULT_EMBARGO_HOURS,
) -> DatasetPlan:
    if len(decision_times) < 3:
        raise ValueError("at least three decision times are required for dataset splits")
    if embargo_hours < 0:
        raise ValueError("embargo_hours must not be negative")
    if any(fraction <= 0 for fraction in fractions) or abs(sum(fractions) - 1.0) > 1e-9:
        raise ValueError("split fractions must be positive and sum to one")

    embargo_seconds = embargo_hours * 3600
    count = len(decision_times)
    first_split = max(1, min(count - 2, int(count * fractions[0])))
    second_split = max(first_split + 1, min(count - 1, int(count * (fractions[0] + fractions[1]))))

    boundaries = (decision_times[first_split], decision_times[second_split])
    gaps = tuple(
        (boundary - embargo_seconds, boundary + embargo_seconds)
        for boundary in boundaries
    )
    ranges = (
        (decision_times[0], gaps[0][0]),
        (gaps[0][1], gaps[1][0]),
        (gaps[1][1], decision_times[-1]),
    )
    windows = tuple(
        SplitWindow(
            name=name,
            start=start,
            end=end,
            bars=sum(start <= moment <= end for moment in decision_times),
        )
        for name, (start, end) in zip(("development", "validation", "out_of_sample"), ranges)
    )
    return DatasetPlan(windows=windows, embargo_seconds=embargo_seconds, embargo_gaps=gaps)


def in_embargo(plan: DatasetPlan, timestamp: int) -> bool:
    return any(start <= timestamp <= end for start, end in plan.embargo_gaps)


def split_for_time(plan: DatasetPlan, timestamp: int) -> str | None:
    if in_embargo(plan, timestamp):
        return None
    for window in plan.windows:
        if window.start <= timestamp <= window.end:
            return window.name
    return None


def build_walk_forward_folds(
    decision_times: tuple[int, ...],
    *,
    train_fraction: float = 0.45,
    test_fraction: float = 0.20,
    step_fraction: float = 0.10,
    embargo_hours: int = _DEFAULT_EMBARGO_HOURS,
    max_folds: int = 6,
    min_test_bars: int = 30,
) -> tuple[WalkForwardFold, ...]:
    count = len(decision_times)
    if count < 10:
        return ()
    if not 0 < train_fraction < 1 or not 0 < test_fraction < 1 or not 0 < step_fraction < 1:
        raise ValueError("walk-forward fractions must be in (0, 1)")
    embargo_seconds = embargo_hours * 3600
    train_end_index = max(10, int(count * train_fraction))
    test_bars = max(1, int(count * test_fraction))
    step_bars = max(1, int(count * step_fraction))
    folds: list[WalkForwardFold] = []
    while len(folds) < max_folds:
        test_end_index = min(count - 1, train_end_index + test_bars - 1)
        train_end = decision_times[train_end_index - 1]
        test_begin = decision_times[train_end_index] + embargo_seconds
        test_finish = decision_times[test_end_index]
        if test_finish <= test_begin:
            break
        folds.append(
            WalkForwardFold(
                index=len(folds) + 1,
                train_start=decision_times[0],
                train_end=train_end,
                test_start=test_begin,
                test_end=test_finish,
            )
        )
        if count - 1 - test_end_index < min_test_bars:
            break
        train_end_index += step_bars
        if train_end_index >= count - 1:
            break
    return tuple(folds)
