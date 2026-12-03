import pytest

from obs_mcp.config import Limits
from obs_mcp.guards import GuardError, check_promql, check_window, step_for

LIMITS = Limits()


def test_accepts_reasonable_query():
    assert check_promql("  rate(x[5m]) ", LIMITS) == "rate(x[5m])"


@pytest.mark.parametrize("query", ["rate(x[2h])", "max_over_time(x[1d])", "rate(x[61m])", "x[90m:1m]"])
def test_rejects_lookback_beyond_limit(query):
    with pytest.raises(GuardError, match="lookback"):
        check_promql(query, LIMITS)


def test_rejects_empty_and_long_queries():
    with pytest.raises(GuardError):
        check_promql("   ", LIMITS)
    with pytest.raises(GuardError, match="longer"):
        check_promql("x" * 501, LIMITS)


@pytest.mark.parametrize("minutes", [0, 61])
def test_window_bounds(minutes):
    with pytest.raises(GuardError):
        check_window(minutes, LIMITS)


def test_step_keeps_points_bounded():
    assert step_for(5, LIMITS) == 15
    assert step_for(60, LIMITS) * LIMITS.max_points_per_series >= 3600
