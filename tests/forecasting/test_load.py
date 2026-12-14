"""负荷预测与层级协调。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ele_trading.forecasting.load_forecast import LoadForecaster

from tests.forecasting.helpers import _request


class TestLoadForecaster:
    def test_fit_predict(self):
        """Load forecaster should fit and predict."""
        # Generate synthetic load data
        dates = pd.date_range("2026-01-01", periods=30 * 24, freq="h")
        load = 100 + 20 * np.sin(2 * np.pi * dates.hour / 24) + np.random.default_rng(42).normal(0, 5, len(dates))
        load_series = pd.Series(load, index=dates)

        forecaster = LoadForecaster(ar_lags=24)
        forecaster.fit(load_series)
        output = forecaster.predict(horizon=96)

        assert len(output.point_forecast) == 96
        assert all(p >= 0 for p in output.point_forecast)
        assert len(output.lower_quantile) == 96
        assert len(output.upper_quantile) == 96


def test_load_fitted_ar_state_changes_forecast_from_climatology():
    """Returning only the time-slot climatology must fail this AR scenario."""
    import numpy as np

    from ele_trading.forecasting.load_forecast import LoadForecaster

    index = pd.date_range(
        "2026-01-01",
        periods=24 * 20,
        freq="h",
        tz="Asia/Shanghai",
    )
    values = [80.0]
    for step in range(1, len(index)):
        values.append(
            12.0
            + 0.86 * values[-1]
            + 4.0 * np.sin(2.0 * np.pi * step / 24.0)
        )
    history = pd.Series(values, index=index)
    next_time = index[-1] + pd.Timedelta(hours=1)
    slot_values = history.loc[
        (history.index.month == next_time.month)
        & (history.index.hour == next_time.hour)
    ]
    climatology_only = float(slot_values.mean())

    result = LoadForecaster(ar_lags=6).fit(history).predict(
        horizon=3,
        start_time=next_time,
        frequency="h",
    )

    assert result.point_forecast[0] != pytest.approx(climatology_only)
    assert result.point_forecast[1] != pytest.approx(
        float(
            history.loc[
                (history.index.month == (next_time + pd.Timedelta(hours=1)).month)
                & (history.index.hour == (next_time + pd.Timedelta(hours=1)).hour)
            ].mean()
        )
    )


@pytest.mark.parametrize(
    "scope_type",
    ["system", "region", "node", "portfolio", "site"],
)
def test_load_model_supports_scopes_and_flags_insufficient_history(
    scope_type: str,
):
    """Silent use of a short load history must fail for every supported scope."""
    from ele_trading.forecasting.load_forecast import LoadForecastModel

    history = pd.Series(
        [10.0, 11.0, 12.0],
        index=pd.date_range(
            "2026-07-01 09:15",
            periods=3,
            freq="15min",
            tz="Asia/Shanghai",
        ),
    )
    request = _request(
        "load",
        scope_type=scope_type,
        scope_id="scope-1",
    )

    result = LoadForecastModel(
        history_by_scope={(scope_type, "scope-1"): history},
        ar_lags=4,
    ).forecast(request)

    assert result.point.tolist() == [12.0, 12.0]
    assert result.unit == "MW"
    assert "degraded:insufficient_history" in result.quality_flags


def test_bottom_up_reconciliation_sums_children_exactly():
    """An aggregate copied from a stale base forecast must fail consistency."""
    from ele_trading.forecasting.load_forecast import bottom_up_reconcile

    index = pd.date_range(
        "2026-07-01 10:15",
        periods=2,
        freq="15min",
        tz="Asia/Shanghai",
    )
    reconciled = bottom_up_reconcile(
        {
            "north": pd.Series([7.0, 8.0], index=index),
            "south": pd.Series([5.0, 6.0], index=index),
        },
        {"system": ("north", "south")},
    )

    assert reconciled["system"].tolist() == [12.0, 14.0]
    assert reconciled["system"].equals(
        reconciled["north"] + reconciled["south"]
    )


def test_bottom_up_reconciliation_overwrites_stale_aggregate_input():
    """Keeping a supplied inconsistent aggregate must fail bottom-up semantics."""
    from ele_trading.forecasting.load_forecast import bottom_up_reconcile

    index = pd.date_range(
        "2026-07-01 10:15",
        periods=2,
        freq="15min",
        tz="Asia/Shanghai",
    )
    reconciled = bottom_up_reconcile(
        {
            "north": pd.Series([7.0, 8.0], index=index),
            "south": pd.Series([5.0, 6.0], index=index),
            "system": pd.Series([99.0, 99.0], index=index),
        },
        {"system": ("north", "south")},
    )

    assert reconciled["system"].tolist() == [12.0, 14.0]


@pytest.mark.parametrize("method", ["least_squares", "constrained"])
def test_reconciliation_projection_enforces_aggregate_consistency(method: str):
    """Leaving independently forecast aggregates inconsistent must fail."""
    from ele_trading.forecasting.load_forecast import reconcile_hierarchy

    index = pd.date_range(
        "2026-07-01 10:15",
        periods=2,
        freq="15min",
        tz="Asia/Shanghai",
    )
    base = pd.DataFrame(
        {
            "system": [20.0, 16.0],
            "north": [7.0, 9.0],
            "south": [8.0, 5.0],
        },
        index=index,
    )
    summing = pd.DataFrame(
        {
            "north": [1.0, 1.0, 0.0],
            "south": [1.0, 0.0, 1.0],
        },
        index=["system", "north", "south"],
    )

    reconciled = reconcile_hierarchy(
        base,
        summing,
        method=method,
    )

    assert reconciled["system"].to_numpy() == pytest.approx(
        (reconciled["north"] + reconciled["south"]).to_numpy()
    )
    if method == "constrained":
        assert (reconciled >= 0.0).all().all()


def test_load_history_rejects_irregular_or_mismatched_frequency():
    """AR must not fit one step size and recurse at another step size."""
    from ele_trading.forecasting.load_forecast import LoadForecastModel

    regular_hourly = pd.Series(
        range(30),
        index=pd.date_range(
            "2026-06-30 04:00",
            periods=30,
            freq="h",
            tz="Asia/Shanghai",
        ),
        dtype=float,
    )
    irregular_index = regular_hourly.index.delete(10).append(
        pd.DatetimeIndex(
            [regular_hourly.index[-1] + pd.Timedelta(hours=1)]
        )
    )
    irregular = pd.Series(
        range(30),
        index=irregular_index,
        dtype=float,
    )
    model = LoadForecastModel(
        history_by_scope={
            ("site", "irregular"): irregular,
            ("site", "hourly"): regular_hourly,
        },
        ar_lags=4,
    )

    with pytest.raises(ValueError, match="regular"):
        model.forecast(
            _request("load", scope_id="irregular", frequency="h")
        )
    with pytest.raises(ValueError, match="frequency"):
        model.forecast(
            _request("load", scope_id="hourly", frequency="15min")
        )
