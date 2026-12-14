"""场景集合、削减与诊断。"""

from __future__ import annotations

import pandas as pd
import pytest

from tests.scenario.helpers import ISSUE_TIME, _scenario, _scenario_set


def test_scenario_contract_rejects_negative_physical_target():
    """Removing physical-target non-negativity must fail this contract."""
    with pytest.raises(ValueError, match="non-negative"):
        _scenario(
            "negative-load",
            1.0,
            {"load": [2.0, -0.1, 3.0]},
        )


def test_scenario_set_rejects_duplicate_ids_and_probability_drift():
    """Dropping ID/probability validation must accept these invalid sets."""
    first = _scenario("same", 0.6, {"price": [1.0, 2.0, 3.0]})
    second = _scenario("same", 0.6, {"price": [2.0, 3.0, 4.0]})

    with pytest.raises(ValueError, match="unique"):
        _scenario_set([first, second])

    second = _scenario("other", 0.6, {"price": [2.0, 3.0, 4.0]})
    with pytest.raises(ValueError, match="sum to 1"):
        _scenario_set([first, second])


def test_scenario_set_rejects_misaligned_index_and_issue_time():
    """Allowing mixed valid-time grids or vintages must fail this set."""
    first = _scenario("first", 0.5, {"price": [1.0, 2.0, 3.0]})
    second = _scenario("second", 0.5, {"price": [2.0, 3.0, 4.0]})
    second.trajectories["price"].index = pd.date_range(
        "2026-07-01 10:30",
        periods=3,
        freq="15min",
        tz="Asia/Shanghai",
    )
    with pytest.raises(ValueError, match="valid-time index"):
        _scenario_set([first, second])

    second = _scenario("second", 0.5, {"price": [2.0, 3.0, 4.0]})
    second.issue_time = ISSUE_TIME - pd.Timedelta(minutes=15)
    with pytest.raises(ValueError, match="issue_time"):
        _scenario_set([first, second])


def test_backward_reduction_is_not_probability_top_k_and_transfers_mass():
    """Replacing Wasserstein reduction with probability top-K loses extremes."""
    from ele_trading.scenario.reduction import reduce_scenarios

    original = _scenario_set(
        [
            _scenario("high-prob-a", 0.45, {"load": [0.0, 0.0, 0.0]}),
            _scenario("high-prob-b", 0.35, {"load": [1.0, 1.0, 1.0]}),
            _scenario("peak", 0.10, {"load": [100.0, 100.0, 100.0]}),
            _scenario("ramp", 0.10, {"load": [0.0, 50.0, 0.0]}),
        ]
    )

    reduced, diagnostics = reduce_scenarios(
        original,
        top_k=2,
        return_diagnostics=True,
    )

    assert {item.scenario_id for item in reduced.scenarios} == {
        "peak",
        "ramp",
    }
    assert [item.scenario_id for item in original.scenarios] == [
        "high-prob-a",
        "high-prob-b",
        "peak",
        "ramp",
    ]
    assert {
        item.scenario_id: item.probability
        for item in reduced.scenarios
    } == pytest.approx({"peak": 0.10, "ramp": 0.90})
    assert diagnostics.probability_transfers == {
        "high-prob-a": "ramp",
        "high-prob-b": "ramp",
    }
    assert diagnostics.critical_peak_scenario_id == "peak"
    assert diagnostics.critical_ramp_scenario_id == "ramp"
    assert diagnostics.critical_events_retained


def test_reduction_reports_drift_and_can_enforce_threshold():
    """Dropping distribution-drift validation must accept this lossy reduction."""
    from ele_trading.scenario.reduction import reduce_scenarios

    original = _scenario_set(
        [
            _scenario("base", 0.60, {"load": [1.0, 1.0, 1.0]}),
            _scenario("middle", 0.20, {"load": [2.0, 3.0, 2.0]}),
            _scenario("peak", 0.10, {"load": [9.0, 9.0, 9.0]}),
            _scenario("ramp", 0.10, {"load": [0.0, 8.0, 0.0]}),
        ]
    )

    reduced, diagnostics = reduce_scenarios(
        original,
        top_k=2,
        return_diagnostics=True,
    )

    assert diagnostics.wasserstein_l1 > 0.0
    assert diagnostics.mean_drift["load"] > 0.0
    assert diagnostics.quantile_drift["load"] > 0.0
    assert reduced.metadata["reduction"]["retained_count"] == 2
    with pytest.raises(ValueError, match="mean drift"):
        reduce_scenarios(
            original,
            top_k=2,
            max_mean_drift=0.01,
        )


def test_reduction_rejects_impossible_critical_event_retention():
    """Silently dropping a distinct peak or ramp violates critical retention."""
    from ele_trading.scenario.reduction import reduce_scenarios

    original = _scenario_set(
        [
            _scenario("base", 0.6, {"load": [1.0, 1.0, 1.0]}),
            _scenario("peak", 0.2, {"load": [9.0, 9.0, 9.0]}),
            _scenario("ramp", 0.2, {"load": [0.0, 8.0, 0.0]}),
        ]
    )

    with pytest.raises(ValueError, match="critical peak/ramp"):
        reduce_scenarios(original, top_k=1)
