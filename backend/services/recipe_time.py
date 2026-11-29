import re
from typing import Optional

_HOUR_RANGE_RE = re.compile(r"(\d+)\s*(?:to|-|–|—)\s*(\d+)\s*(?:hours?|hrs?|hr)\b", re.IGNORECASE)
_MIN_RANGE_RE = re.compile(r"(\d+)\s*(?:to|-|–|—)\s*(\d+)\s*(?:minutes?|mins?|min)\b", re.IGNORECASE)
_HOUR_SINGLE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|hr)\b", re.IGNORECASE)
_MIN_SINGLE_RE = re.compile(r"(\d+)\s*(?:minutes?|mins?|min)\b", re.IGNORECASE)


def extract_step_minutes(step) -> int:
    """Return conservative duration in minutes for one step from timing_minutes and text."""
    if isinstance(step, dict):
        timing = step.get("timing_minutes")
        instruction = str(step.get("instruction") or "")
    else:
        timing = getattr(step, "timing_minutes", None)
        instruction = str(getattr(step, "instruction", "") or "")

    explicit = 0
    if isinstance(timing, (int, float)) and timing > 0:
        explicit = int(round(timing))

    candidates: list[int] = [explicit] if explicit > 0 else []

    cleaned = instruction
    for m in _HOUR_RANGE_RE.finditer(cleaned):
        candidates.append(int(m.group(2)) * 60)
    cleaned_no_hr_ranges = _HOUR_RANGE_RE.sub(" ", cleaned)

    for m in _MIN_RANGE_RE.finditer(cleaned_no_hr_ranges):
        candidates.append(int(m.group(2)))
    cleaned_no_ranges = _MIN_RANGE_RE.sub(" ", cleaned_no_hr_ranges)

    for m in _HOUR_SINGLE_RE.finditer(cleaned_no_ranges):
        candidates.append(int(round(float(m.group(1)) * 60)))

    for m in _MIN_SINGLE_RE.finditer(cleaned_no_ranges):
        candidates.append(int(m.group(1)))

    return max(candidates) if candidates else 0


def sum_step_minutes(steps: list) -> int:
    """Sum step durations across all steps."""
    return sum(extract_step_minutes(step) for step in (steps or []))


def reconcile_recipe_times(
    prep_time_minutes: Optional[int],
    cook_time_minutes: Optional[int],
    steps: list,
) -> tuple[Optional[int], Optional[int], Optional[int]]:
    """Return (prep_time_minutes, cook_time_minutes, total_time_minutes) consistent with step durations."""
    step_total = sum_step_minutes(steps)
    prep = max(0, int(prep_time_minutes)) if prep_time_minutes is not None else None
    cook = max(0, int(cook_time_minutes)) if cook_time_minutes is not None else None

    if prep is None and cook is None:
        if step_total > 0:
            return 0, step_total, step_total
        return None, None, None

    if prep is not None and cook is None:
        if step_total > 0:
            return prep, step_total, prep + step_total
        return prep, None, prep

    if prep is None and cook is not None:
        eff_cook = max(cook, step_total)
        return 0, eff_cook, eff_cook

    assert prep is not None and cook is not None
    if prep + cook < step_total:
        cook = step_total - prep
    return prep, cook, prep + cook
