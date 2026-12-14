"""联合场景的分位数与概率校验。"""

from __future__ import annotations

import pandas as pd
import pytest

from tests.scenario.helpers import ISSUE_TIME, VALID_TIMES


def _forecast_result(
    target: str,
    point_values: list[float],
    *,
    quantile_values: dict[float, list[float]],
    unit: str,
):
    from ele_trading.forecasting.contracts import (
        ForecastRequest,
        ForecastResult,
    )

    levels = tuple(sorted(quantile_values))
    request = ForecastRequest(
        target=target,
        scope_type="site",
        scope_id="north-1",
        horizon=len(point_values),
        frequency="15min",
        issue_time=ISSUE_TIME,
        quantiles=levels,
    )
    index = VALID_TIMES[: len(point_values)]
    return ForecastResult(
        request=request,
        point=pd.Series(point_values, index=index, dtype=float),
        quantiles={
            level: pd.Series(
                quantile_values[level],
                index=index,
                dtype=float,
            )
            for level in levels
        },
        unit=unit,
        model_version=f"{target}-v1",
        feature_as_of=ISSUE_TIME - pd.Timedelta(minutes=15),
    )


def _joint_forecasts(*, price_with_distinct_median: bool = False):
    price_quantiles = {
        0.1: [270.0],
        0.9: [370.0],
    }
    if price_with_distinct_median:
        price_quantiles[0.5] = [330.0]
    return {
        "price_forecast": _forecast_result(
            "price",
            [300.0],
            quantile_values=price_quantiles,
            unit="CNY/MWh",
        ),
        "load_forecast": _forecast_result(
            "load",
            [8.0],
            quantile_values={0.1: [7.0], 0.9: [9.0]},
            unit="MW",
        ),
        "wind_forecast": _forecast_result(
            "wind_power",
            [2.0],
            quantile_values={0.1: [1.0], 0.9: [3.0]},
            unit="MW",
        ),
        "pv_forecast": _forecast_result(
            "pv_power",
            [1.0],
            quantile_values={0.1: [0.5], 0.9: [1.5]},
            unit="MW",
        ),
    }


def test_joint_builder_preserves_forecast_median_distinct_from_point():
    """Overwriting supplied q0.5 with point destroys the forecast distribution."""
    from ele_trading.scenario.joint_builder import build_joint_scenarios

    scenario_set = build_joint_scenarios(
        **_joint_forecasts(price_with_distinct_median=True),
        num_scenarios=5,
        requested_quantiles={"price": (0.5,)},
        random_seed=19,
    )

    assert [
        item.trajectories["price"].iloc[0]
        for item in scenario_set.scenarios
    ] == pytest.approx([330.0] * 5)


def test_joint_builder_uses_supplied_median_when_tail_quantiles_requested():
    """Selecting tail anchors must not replace an available q0.5 with point."""
    import numpy as np

    from ele_trading.scenario.joint_builder import build_joint_scenarios

    scenario_set = build_joint_scenarios(
        **_joint_forecasts(price_with_distinct_median=True),
        num_scenarios=2001,
        requested_quantiles={"price": (0.1, 0.9)},
        method="mc",
        random_seed=29,
    )
    prices = [
        item.trajectories["price"].iloc[0]
        for item in scenario_set.scenarios
    ]

    assert float(np.median(prices)) == pytest.approx(330.0, abs=2.0)


@pytest.mark.parametrize(
    "invalid_feature_as_of",
    [
        ISSUE_TIME + pd.Timedelta(minutes=15),
        pd.NaT,
        pd.Timestamp("2026-07-01 09:45"),
    ],
    ids=["future", "nat", "timezone-naive"],
)
def test_joint_builder_revalidates_mutated_feature_as_of(
    invalid_feature_as_of,
):
    """Post-construction mutation must not bypass forecast provenance checks."""
    from ele_trading.scenario.joint_builder import build_joint_scenarios

    forecasts = _joint_forecasts()
    forecasts["load_forecast"].feature_as_of = invalid_feature_as_of

    with pytest.raises(ValueError, match="feature_as_of"):
        build_joint_scenarios(
            **forecasts,
            num_scenarios=3,
        )
