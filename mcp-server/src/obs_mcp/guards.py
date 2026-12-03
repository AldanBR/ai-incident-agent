"""Input validation for model-supplied queries. Fail closed, explain why."""

from __future__ import annotations

import re

from .config import Limits

# PromQL is read-only by nature, but the model should not be able to run
# arbitrarily expensive queries against the TSDB.
_RANGE_SELECTOR = re.compile(r"\[(\d+)([smhdwy])(?::\d*[smhdwy]?)?\]")
_UNIT_MINUTES = {"s": 1 / 60, "m": 1, "h": 60, "d": 1440, "w": 10080, "y": 525600}


class GuardError(ValueError):
    """The request breaks a guardrail; the message is safe to show to the model."""


def check_window(minutes: int, limits: Limits) -> int:
    if minutes < 1:
        raise GuardError("window_minutes must be >= 1")
    if minutes > limits.max_window_minutes:
        raise GuardError(f"window_minutes must be <= {limits.max_window_minutes}")
    return minutes


def check_promql(query: str, limits: Limits) -> str:
    query = query.strip()
    if not query:
        raise GuardError("query must not be empty")
    if len(query) > limits.max_query_chars:
        raise GuardError(f"query longer than {limits.max_query_chars} characters")
    for amount, unit in _RANGE_SELECTOR.findall(query):
        if int(amount) * _UNIT_MINUTES[unit] > limits.max_window_minutes:
            raise GuardError(f"range selector [{amount}{unit}] exceeds the {limits.max_window_minutes}m lookback limit")
    return query


def step_for(minutes: int, limits: Limits) -> int:
    """Pick a step so a range query never returns more than max_points_per_series points."""
    seconds = minutes * 60
    return max(15, -(-seconds // limits.max_points_per_series))
