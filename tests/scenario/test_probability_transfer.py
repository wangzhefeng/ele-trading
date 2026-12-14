"""削减中的概率转移与边界。"""

from __future__ import annotations

import pandas as pd
import pytest

from tests.scenario.helpers import ISSUE_TIME, VALID_TIMES


def _scenario(
    scenario_id: str,
    probability: float,
    values: list[float],
):
    from ele_trading.scenario.contracts import Scenario

    return Scenario(
        scenario_id=scenario_id,
        probability=probability,
        issue_time=ISSUE_TIME,
        trajectories={
            "load": pd.Series(
                values,
                index=VALID_TIMES[: len(values)],
                dtype=float,
            )
        },
        seed=23,
        source_versions={"load": "load-v1"},
    )


def _scenario_set(scenarios):
    from ele_trading.scenario.contracts import ScenarioSet

    return ScenarioSet(
        horizon=scenarios[0].horizon,
        valid_time_index=scenarios[0].valid_time_index,
        units={"load": "MW"},
        scenarios=tuple(scenarios),
    )


def test_scenario_set_rejects_inconsistent_source_versions_at_construction():
    """Late property failure is too weak for a ScenarioSet provenance contract."""
    first = _scenario("first", 0.5, [1.0, 1.0, 1.0])
    second = _scenario("second", 0.5, [2.0, 2.0, 2.0])
    second.source_versions["load"] = "load-v2"

    with pytest.raises(ValueError, match="source_versions"):
        _scenario_set([first, second])


def test_reduction_top_k_equal_count_preserves_duplicate_scenario_weights():
    """A retained duplicate must keep its own mass instead of becoming zero."""
    from ele_trading.scenario.reduction import reduce_scenarios

    original = _scenario_set(
        [
            _scenario("duplicate-a", 0.4, [1.0, 1.0, 1.0]),
            _scenario("duplicate-b", 0.6, [1.0, 1.0, 1.0]),
        ]
    )

    reduced, diagnostics = reduce_scenarios(
        original,
        top_k=2,
        return_diagnostics=True,
    )

    assert {
        item.scenario_id: item.probability
        for item in reduced.scenarios
    } == pytest.approx({"duplicate-a": 0.4, "duplicate-b": 0.6})
    assert diagnostics.probability_transfers == {}


def test_reduction_transfers_only_removed_duplicate_probability():
    """Retained duplicate mass must not be reassigned to another retained path."""
    from ele_trading.scenario.reduction import reduce_scenarios

    original = _scenario_set(
        [
            _scenario("duplicate-a", 0.1, [0.0, 0.0, 0.0]),
            _scenario("duplicate-b", 0.2, [0.0, 0.0, 0.0]),
            _scenario("duplicate-c", 0.3, [0.0, 0.0, 0.0]),
            _scenario("peak", 0.2, [100.0, 100.0, 100.0]),
            _scenario("ramp", 0.2, [0.0, 50.0, 0.0]),
        ]
    )

    reduced, diagnostics = reduce_scenarios(
        original,
        top_k=4,
        return_diagnostics=True,
    )

    assert {
        item.scenario_id: item.probability
        for item in reduced.scenarios
    } == pytest.approx(
        {
            "duplicate-b": 0.3,
            "duplicate-c": 0.3,
            "peak": 0.2,
            "ramp": 0.2,
        }
    )
    assert diagnostics.probability_transfers == {
        "duplicate-a": "duplicate-b"
    }
