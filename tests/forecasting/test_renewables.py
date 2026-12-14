"""可再生能源物理与统计预测。"""

from __future__ import annotations

import pandas as pd
import pytest

from tests.forecasting.helpers import _request, _valid_times


def test_wind_physical_curve_enforces_cut_points_capacity_and_availability():
    """Ignoring turbine cut points or availability must fail MW output bounds."""
    from ele_trading.forecasting.renewable_forecast import (
        RenewablePowerForecastModel,
    )

    request = _request("wind_power", horizon=6)
    request.data = {
        "wind_speed": pd.Series(
            [2.0, 3.0, 7.5, 12.0, 20.0, 25.0],
            index=_valid_times(request),
        ),
        "availability": [1.0, 1.0, 1.0, 0.5, 0.5, 1.0],
        "feature_as_of": pd.Timestamp(
            "2026-07-01 09:45",
            tz="Asia/Shanghai",
        ),
        "weather_variable": "wind_speed",
        "weather_unit": "m/s",
    }
    result = RenewablePowerForecastModel(
        target="wind_power",
        mode="physical",
        capacity_by_scope={("site", "north-1"): 10.0},
    ).forecast(request)

    expected_mid = 10.0 * (
        (7.5**3 - 3.0**3) / (12.0**3 - 3.0**3)
    )
    assert result.point.tolist() == pytest.approx(
        [0.0, 0.0, expected_mid, 5.0, 5.0, 0.0]
    )
    assert result.unit == "MW"
    assert result.point.between(0.0, 10.0).all()


def test_pv_physical_forecast_is_zero_at_night_and_availability_bounded():
    """Positive irradiance must not produce PV power during local night."""
    from ele_trading.forecasting.renewable_forecast import (
        RenewablePowerForecastModel,
    )

    request = _request(
        "pv_power",
        horizon=12,
        frequency="h",
        issue_time=pd.Timestamp("2026-07-01 00:00", tz="Asia/Shanghai"),
    )
    request.data = {
        "irradiance": pd.Series(
            [1000.0] * 12,
            index=_valid_times(request),
        ),
        "availability": 0.5,
        "feature_as_of": pd.Timestamp(
            "2026-06-30 23:00",
            tz="Asia/Shanghai",
        ),
        "site_timezone": "Asia/Shanghai",
        "weather_variable": "irradiance",
        "weather_unit": "W/m2",
    }
    result = RenewablePowerForecastModel(
        target="pv_power",
        mode="physical",
        capacity_by_scope={("site", "north-1"): 4.0},
    ).forecast(request)

    assert result.point.iloc[:5].tolist() == [0.0] * 5
    assert result.point.iloc[5:].tolist() == [2.0] * 7
    assert result.point.max() == 2.0


def test_renewable_external_path_clips_invalid_provider_values():
    """Passing through negative or over-capacity external values must fail."""
    from ele_trading.forecasting.renewable_forecast import (
        RenewableForecastVintage,
        RenewablePowerForecastModel,
    )

    class Adapter:
        def get_forecast(self, request):
            return RenewableForecastVintage(
                issue_time=pd.Timestamp(
                    "2026-07-01 09:45",
                    tz="Asia/Shanghai",
                ),
                values=pd.Series(
                    [-2.0, 20.0],
                    index=pd.date_range(
                        "2026-07-01 10:15",
                        periods=2,
                        freq="15min",
                        tz="Asia/Shanghai",
                    ),
                ),
            )

    result = RenewablePowerForecastModel(
        target="wind_power",
        mode="external",
        capacity_by_scope={("site", "north-1"): 5.0},
        adapter=Adapter(),
    ).forecast(
        _request(
            "wind_power",
            data={"availability": 0.8},
        )
    )

    assert result.point.tolist() == [0.0, 4.0]
    assert result.feature_as_of == pd.Timestamp(
        "2026-07-01 09:45",
        tz="Asia/Shanghai",
    )
    assert "source:external" in result.quality_flags


def test_renewable_statistical_baseline_is_visible_and_bounded():
    """A hidden overall-mean fallback must fail this persistence baseline."""
    from ele_trading.forecasting.renewable_forecast import (
        RenewablePowerForecastModel,
    )

    history = pd.Series(
        [1.0, 8.0],
        index=pd.date_range(
            "2026-07-01 09:30",
            periods=2,
            freq="15min",
            tz="Asia/Shanghai",
        ),
    )
    result = RenewablePowerForecastModel(
        target="wind_power",
        mode="statistical",
        capacity_by_scope={("site", "north-1"): 5.0},
        history_by_scope={("site", "north-1"): history},
    ).forecast(_request("wind_power"))

    assert result.point.tolist() == [5.0, 5.0]
    assert "baseline:statistical-persistence" in result.quality_flags


def test_renewable_portfolio_aggregation_sums_site_forecasts():
    """Forecasting a portfolio as one invented site must fail aggregation."""
    from ele_trading.forecasting.renewable_forecast import (
        RenewablePowerForecastModel,
    )

    request = _request(
        "wind_power",
        scope_type="portfolio",
        scope_id="portfolio-1",
    )
    valid_times = _valid_times(request)
    feature_as_of = pd.Timestamp(
        "2026-07-01 09:45",
        tz="Asia/Shanghai",
    )
    request.data = {
        "site_data": {
            "site-a": {
                "wind_speed": pd.Series(
                    [12.0, 12.0],
                    index=valid_times,
                ),
                "feature_as_of": feature_as_of,
                "weather_variable": "wind_speed",
                "weather_unit": "m/s",
            },
            "site-b": {
                "wind_speed": pd.Series(
                    [12.0, 25.0],
                    index=valid_times,
                ),
                "feature_as_of": feature_as_of,
                "weather_variable": "wind_speed",
                "weather_unit": "m/s",
            },
        }
    }
    result = RenewablePowerForecastModel(
        target="wind_power",
        mode="physical",
        capacity_by_scope={
            ("site", "site-a"): 3.0,
            ("site", "site-b"): 4.0,
        },
        members_by_scope={
            ("portfolio", "portfolio-1"): ("site-a", "site-b"),
        },
    ).forecast(request)

    assert result.point.tolist() == [7.0, 3.0]
    assert result.point.max() <= 7.0
    assert "aggregate:bottom_up" in result.quality_flags


def test_legacy_wind_and_pv_physical_paths_no_longer_need_deleted_package():
    """Physical wind and PV forecasts must work directly from weather inputs."""
    from ele_trading.forecasting.pv_forecast import PVPowerForecaster
    from ele_trading.forecasting.wind_forecast import WindPowerForecaster

    index = pd.date_range(
        "2026-07-01 12:00",
        periods=3,
        freq="h",
        tz="Asia/Shanghai",
    )
    wind = WindPowerForecaster(mode="physics").forecast_from_weather(
        pd.DataFrame(
            {"wind_speed": [2.0, 12.0, 25.0]},
            index=index,
        ),
        capacity_mw=5.0,
        equiv_hours=2920.0,
    )
    pv = PVPowerForecaster(
        mode="physics",
        timezone="Asia/Shanghai",
    ).forecast_from_weather(
        pd.DataFrame(
            {"ghi": [0.0, 1000.0, 500.0]},
            index=index,
        ),
        capacity_mw=4.0,
        equiv_hours=4380.0,
    )

    assert wind.point_forecast == pytest.approx([0.0, 5.0, 0.0])
    assert pv.point_forecast == pytest.approx([0.0, 4.0, 2.0])


def test_pv_night_rule_uses_explicit_site_timezone_not_display_timezone():
    """The same instants must not change PV output when index timezone changes."""
    from ele_trading.forecasting.renewable_forecast import (
        RenewablePowerForecastModel,
    )

    asia_request = _request(
        "pv_power",
        horizon=1,
        frequency="h",
        issue_time=pd.Timestamp(
            "2026-07-01 11:00",
            tz="Asia/Shanghai",
        ),
    )
    utc_request = _request(
        "pv_power",
        horizon=1,
        frequency="h",
        issue_time=pd.Timestamp(
            "2026-07-01 03:00",
            tz="UTC",
        ),
    )
    feature_as_of = pd.Timestamp("2026-07-01 02:00", tz="UTC")
    asia_request.data = {
        "irradiance": pd.Series(
            [1000.0],
            index=_valid_times(asia_request),
        ),
        "feature_as_of": feature_as_of,
        "site_timezone": "Asia/Shanghai",
        "weather_variable": "irradiance",
        "weather_unit": "W/m2",
    }
    utc_request.data = {
        "irradiance": pd.Series(
            [1000.0],
            index=_valid_times(utc_request),
        ),
        "feature_as_of": feature_as_of,
        "site_timezone": "Asia/Shanghai",
        "weather_variable": "irradiance",
        "weather_unit": "W/m2",
    }
    model = RenewablePowerForecastModel(
        target="pv_power",
        mode="physical",
        capacity_by_scope={("site", "north-1"): 4.0},
    )

    asia = model.forecast(asia_request)
    utc = model.forecast(utc_request)

    assert asia.point.tolist() == [4.0]
    assert utc.point.tolist() == asia.point.tolist()


def test_pv_forecast_requires_explicit_site_timezone():
    """Falling back to the request index timezone must remain impossible."""
    from ele_trading.forecasting.renewable_forecast import (
        RenewablePowerForecastModel,
    )

    request = _request("pv_power")
    request.data = {
        "irradiance": pd.Series(
            [1000.0, 1000.0],
            index=_valid_times(request),
        ),
        "feature_as_of": pd.Timestamp(
            "2026-07-01 09:30",
            tz="Asia/Shanghai",
        ),
        "weather_variable": "irradiance",
        "weather_unit": "W/m2",
    }

    with pytest.raises(ValueError, match="site_timezone"):
        RenewablePowerForecastModel(
            target="pv_power",
            mode="physical",
            capacity_by_scope={("site", "north-1"): 4.0},
        ).forecast(request)


def test_statistical_renewable_reports_actual_history_source_and_as_of():
    """Replacing the participating observation time with request time must fail."""
    from ele_trading.forecasting.renewable_forecast import (
        RenewablePowerForecastModel,
    )

    history = pd.Series(
        [2.0, 3.0, 4.0],
        index=pd.date_range(
            "2026-07-01 09:15",
            periods=3,
            freq="15min",
            tz="Asia/Shanghai",
        ),
    )
    result = RenewablePowerForecastModel(
        target="wind_power",
        mode="statistical",
        capacity_by_scope={("site", "north-1"): 5.0},
        history_by_scope={("site", "north-1"): history},
    ).forecast(_request("wind_power"))

    assert result.feature_as_of == history.index[-1]
    assert "source:historical_output" in result.quality_flags
