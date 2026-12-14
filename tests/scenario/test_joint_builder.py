"""联合场景生成与对齐。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tests.scenario.helpers import ISSUE_TIME, VALID_TIMES


def _forecast_result(
    target: str,
    point_values: list[float],
    *,
    lower_offset: float = 1.0,
    upper_offset: float = 1.0,
    unit: str = "MW",
    issue_time: pd.Timestamp = ISSUE_TIME,
    valid_times: pd.DatetimeIndex = VALID_TIMES,
    model_version: str | None = None,
):
    from ele_trading.forecasting.contracts import (
        ForecastRequest,
        ForecastResult,
    )

    request = ForecastRequest(
        target=target,
        scope_type="site",
        scope_id="north-1",
        horizon=len(point_values),
        frequency="15min",
        issue_time=issue_time,
        quantiles=(0.1, 0.9),
    )
    point = pd.Series(point_values, index=valid_times, dtype=float)
    return ForecastResult(
        request=request,
        point=point,
        quantiles={
            0.1: point - lower_offset,
            0.9: point + upper_offset,
        },
        unit=unit,
        model_version=model_version or f"{target}-v1",
        feature_as_of=issue_time - pd.Timedelta(minutes=15),
    )


def _joint_forecasts(*, horizon: int = 3):
    values = {
        "price": [300.0, 320.0, 340.0][:horizon],
        "load": [8.0, 9.0, 10.0][:horizon],
        "wind_power": [2.0, 2.5, 3.0][:horizon],
        "pv_power": [1.0, 1.5, 2.0][:horizon],
    }
    index = VALID_TIMES[:horizon]
    return {
        "price_forecast": _forecast_result(
            "price",
            values["price"],
            lower_offset=30.0,
            upper_offset=30.0,
            unit="CNY/MWh",
            valid_times=index,
        ),
        "load_forecast": _forecast_result(
            "load",
            values["load"],
            lower_offset=2.0,
            upper_offset=2.0,
            valid_times=index,
        ),
        "wind_forecast": _forecast_result(
            "wind_power",
            values["wind_power"],
            lower_offset=0.8,
            upper_offset=0.8,
            valid_times=index,
        ),
        "pv_forecast": _forecast_result(
            "pv_power",
            values["pv_power"],
            lower_offset=0.5,
            upper_offset=0.5,
            valid_times=index,
        ),
    }


def test_joint_builder_defaults_to_lhs_and_is_reproducible():
    """Changing the default sampler or seed handling must change this output."""
    from ele_trading.scenario.joint_builder import build_joint_scenarios

    forecasts = _joint_forecasts()
    first = build_joint_scenarios(
        **forecasts,
        num_scenarios=12,
        random_seed=123,
    )
    second = build_joint_scenarios(
        **forecasts,
        num_scenarios=12,
        random_seed=123,
    )

    assert first.metadata["sampling_method"] == "lhs"
    assert first.metadata["random_seed"] == 123
    assert first.source_versions == {
        "price": "price-v1",
        "load": "load-v1",
        "wind_power": "wind_power-v1",
        "pv_power": "pv_power-v1",
    }
    for left, right in zip(first.scenarios, second.scenarios):
        assert left.scenario_id == right.scenario_id
        for target in first.units:
            assert left.trajectories[target].equals(
                right.trajectories[target]
            )


def test_joint_builder_preserves_mc_compatibility():
    """Removing explicit MC support must fail this sampling contract."""
    from ele_trading.scenario.joint_builder import build_joint_scenarios

    scenarios = build_joint_scenarios(
        **_joint_forecasts(),
        num_scenarios=7,
        random_seed=9,
        method="mc",
    )

    assert scenarios.metadata["sampling_method"] == "mc"
    assert len(scenarios.scenarios) == 7
    assert sum(item.probability for item in scenarios.scenarios) == pytest.approx(
        1.0
    )


def test_joint_builder_preserves_requested_correlation_direction():
    """Discarding the copula correlation must erase this positive direction."""
    from ele_trading.scenario.joint_builder import build_joint_scenarios

    correlation = np.eye(4)
    correlation[0, 1] = correlation[1, 0] = 0.85
    scenarios = build_joint_scenarios(
        **_joint_forecasts(horizon=1),
        num_scenarios=600,
        random_seed=77,
        correlation_matrix=correlation,
    )
    price = np.array(
        [item.trajectories["price"].iloc[0] for item in scenarios.scenarios]
    )
    load = np.array(
        [item.trajectories["load"].iloc[0] for item in scenarios.scenarios]
    )

    assert np.corrcoef(price, load)[0, 1] > 0.7
    assert np.asarray(scenarios.metadata["correlation_matrix"]) == pytest.approx(
        correlation
    )


def test_joint_builder_rejects_misaligned_sources_and_bad_correlation():
    """Silently realigning forecasts or repairing invalid correlation is unsafe."""
    from ele_trading.scenario.joint_builder import build_joint_scenarios

    forecasts = _joint_forecasts()
    misaligned_load = _forecast_result(
        "load",
        [8.0, 9.0, 10.0],
    )
    shifted_index = pd.date_range(
        "2026-07-01 10:30",
        periods=3,
        freq="15min",
        tz="Asia/Shanghai",
    )
    misaligned_load.point.index = shifted_index
    for quantile in misaligned_load.quantiles.values():
        quantile.index = shifted_index
    forecasts["load_forecast"] = misaligned_load
    with pytest.raises(ValueError, match="aligned valid-time"):
        build_joint_scenarios(**forecasts, num_scenarios=3)

    bad_correlation = np.eye(4)
    bad_correlation[0, 1] = 0.8
    with pytest.raises(ValueError, match="symmetric"):
        build_joint_scenarios(
            **_joint_forecasts(),
            num_scenarios=3,
            correlation_matrix=bad_correlation,
        )


def test_joint_builder_accepts_full_cross_time_residual_correlation():
    """Reducing dependency to only four same-time targets loses serial shape."""
    from ele_trading.scenario.joint_builder import build_joint_scenarios

    dimension = 2 * 4
    correlation = np.eye(dimension)
    price_time_zero = 0
    price_time_one = 4
    correlation[price_time_zero, price_time_one] = 0.8
    correlation[price_time_one, price_time_zero] = 0.8
    scenarios = build_joint_scenarios(
        **_joint_forecasts(horizon=2),
        num_scenarios=600,
        random_seed=31,
        correlation_matrix=correlation,
    )
    prices = np.vstack(
        [
            item.trajectories["price"].to_numpy(dtype=float)
            for item in scenarios.scenarios
        ]
    )

    assert np.corrcoef(prices[:, 0], prices[:, 1])[0, 1] > 0.65
    assert scenarios.metadata["correlation_scope"] == "target_time"
