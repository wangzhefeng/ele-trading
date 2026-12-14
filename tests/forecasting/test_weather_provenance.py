"""物理预测气象来源约束。"""

from __future__ import annotations

import pandas as pd
import pytest

from tests.forecasting.helpers import _request, _valid_times


def _weather_result(
    renewable_request,
    *,
    weather_variable: str,
    unit: str,
    scope_type: str | None = None,
    scope_id: str | None = None,
):
    from ele_trading.forecasting.contracts import ForecastResult

    weather_request = _request(
        "weather",
        scope_type=scope_type or renewable_request.scope_type,
        scope_id=scope_id or renewable_request.scope_id,
        horizon=renewable_request.horizon,
        frequency=renewable_request.frequency,
        issue_time=renewable_request.issue_time,
        quantiles=renewable_request.quantiles,
        data={"weather_variable": weather_variable},
    )
    point = pd.Series(
        [12.0] * renewable_request.horizon,
        index=_valid_times(weather_request),
    )
    return ForecastResult(
        request=weather_request,
        point=point,
        quantiles={
            level: point.copy()
            for level in renewable_request.quantiles
        },
        unit=unit,
        model_version="weather-v1",
        feature_as_of=renewable_request.issue_time
        - pd.Timedelta(minutes=15),
    )


def test_physical_renewable_rejects_bare_weather_array_without_as_of():
    """Inventing request.issue_time for an unversioned weather array must fail."""
    from ele_trading.forecasting.renewable_forecast import (
        RenewablePowerForecastModel,
    )

    model = RenewablePowerForecastModel(
        target="wind_power",
        mode="physical",
        capacity_by_scope={("site", "north-1"): 5.0},
    )

    with pytest.raises(ValueError, match="feature_as_of|weather forecast"):
        model.forecast(
            _request(
                "wind_power",
                data={
                    "wind_speed": [8.0, 9.0],
                    "weather_variable": "wind_speed",
                    "weather_unit": "m/s",
                },
            )
        )


def test_physical_renewable_uses_explicit_as_of_and_aligned_weather_series():
    """Replacing actual weather provenance with request time must fail."""
    from ele_trading.forecasting.renewable_forecast import (
        RenewablePowerForecastModel,
    )

    request = _request("wind_power")
    feature_as_of = pd.Timestamp(
        "2026-07-01 09:30",
        tz="Asia/Shanghai",
    )
    request.data = {
        "wind_speed": pd.Series(
            [12.0, 12.0],
            index=_valid_times(request),
        ),
        "feature_as_of": feature_as_of,
        "weather_variable": "wind_speed",
        "weather_unit": "m/s",
    }

    result = RenewablePowerForecastModel(
        target="wind_power",
        mode="physical",
        capacity_by_scope={("site", "north-1"): 5.0},
    ).forecast(request)

    assert result.point.tolist() == [5.0, 5.0]
    assert result.feature_as_of == feature_as_of
    assert "source:explicit_weather" in result.quality_flags


def test_physical_renewable_rejects_future_or_misaligned_weather():
    """Future or wrong-grid weather must not enter a physical forecast."""
    from ele_trading.forecasting.renewable_forecast import (
        RenewablePowerForecastModel,
    )

    model = RenewablePowerForecastModel(
        target="wind_power",
        mode="physical",
        capacity_by_scope={("site", "north-1"): 5.0},
    )
    future_request = _request(
        "wind_power",
        data={
            "wind_speed": pd.Series(
                [12.0, 12.0],
                index=pd.date_range(
                    "2026-07-01 10:15",
                    periods=2,
                    freq="15min",
                    tz="Asia/Shanghai",
                ),
            ),
            "feature_as_of": pd.Timestamp(
                "2026-07-01 10:30",
                tz="Asia/Shanghai",
            ),
            "weather_variable": "wind_speed",
            "weather_unit": "m/s",
        },
    )
    misaligned_request = _request(
        "wind_power",
        data={
            "wind_speed": pd.Series(
                [12.0, 12.0],
                index=pd.date_range(
                    "2026-07-01 10:30",
                    periods=2,
                    freq="15min",
                    tz="Asia/Shanghai",
                ),
            ),
            "feature_as_of": pd.Timestamp(
                "2026-07-01 09:30",
                tz="Asia/Shanghai",
            ),
            "weather_variable": "wind_speed",
            "weather_unit": "m/s",
        },
    )

    with pytest.raises(ValueError, match="feature_as_of"):
        model.forecast(future_request)
    with pytest.raises(ValueError, match="valid-time index"):
        model.forecast(misaligned_request)


def test_physical_renewable_accepts_weather_forecast_result_provenance():
    """Dropping a weather ForecastResult's as-of metadata must fail."""
    from ele_trading.forecasting.contracts import ForecastResult
    from ele_trading.forecasting.renewable_forecast import (
        RenewablePowerForecastModel,
    )

    renewable_request = _request("wind_power")
    weather_request = _request(
        "weather",
        data={"weather_variable": "wind_speed"},
    )
    index = _valid_times(weather_request)
    weather_point = pd.Series([12.0, 12.0], index=index)
    weather_result = ForecastResult(
        request=weather_request,
        point=weather_point,
        quantiles={
            0.1: weather_point.copy(),
            0.9: weather_point.copy(),
        },
        unit="m/s",
        model_version="weather-v1",
        feature_as_of=pd.Timestamp(
            "2026-07-01 09:45",
            tz="Asia/Shanghai",
        ),
        quality_flags=("source:archived",),
    )
    renewable_request.data = {
        "weather_forecast": weather_result,
        "weather_variable": "wind_speed",
    }

    result = RenewablePowerForecastModel(
        target="wind_power",
        mode="physical",
        capacity_by_scope={("site", "north-1"): 5.0},
    ).forecast(renewable_request)

    assert result.point.tolist() == [5.0, 5.0]
    assert result.feature_as_of == weather_result.feature_as_of
    assert "source:weather_forecast" in result.quality_flags


def test_physical_renewable_rejects_future_weather_forecast_issue_time():
    """An old feature cutoff must not hide a future weather forecast vintage."""
    from ele_trading.forecasting.contracts import ForecastResult
    from ele_trading.forecasting.renewable_forecast import (
        RenewablePowerForecastModel,
    )

    renewable_request = _request(
        "wind_power",
        horizon=1,
        frequency="h",
    )
    weather_request = _request(
        "weather",
        horizon=1,
        frequency="30min",
        issue_time=pd.Timestamp(
            "2026-07-01 10:30",
            tz="Asia/Shanghai",
        ),
        data={"weather_variable": "wind_speed"},
    )
    weather_point = pd.Series(
        [12.0],
        index=_valid_times(weather_request),
    )
    weather_result = ForecastResult(
        request=weather_request,
        point=weather_point,
        quantiles={
            0.1: weather_point.copy(),
            0.9: weather_point.copy(),
        },
        unit="m/s",
        model_version="weather-v1",
        feature_as_of=pd.Timestamp(
            "2026-07-01 09:45",
            tz="Asia/Shanghai",
        ),
    )
    renewable_request.data = {
        "weather_forecast": weather_result,
        "weather_variable": "wind_speed",
    }

    with pytest.raises(ValueError, match="issue_time"):
        RenewablePowerForecastModel(
            target="wind_power",
            mode="physical",
            capacity_by_scope={("site", "north-1"): 5.0},
        ).forecast(renewable_request)


def test_physical_renewable_rejects_duck_typed_weather_forecast():
    """A values/issue_time lookalike must not bypass ForecastResult contracts."""
    from ele_trading.forecasting.renewable_forecast import (
        RenewablePowerForecastModel,
    )

    request = _request("wind_power")

    class DuckWeatherForecast:
        values = pd.Series([12.0, 12.0], index=_valid_times(request))
        issue_time = pd.Timestamp(
            "2026-07-01 09:45",
            tz="Asia/Shanghai",
        )

    request.data = {
        "weather_variable": "wind_speed",
        "weather_forecast": DuckWeatherForecast(),
    }

    with pytest.raises(ValueError, match="ForecastResult"):
        RenewablePowerForecastModel(
            target="wind_power",
            mode="physical",
            capacity_by_scope={("site", "north-1"): 5.0},
        ).forecast(request)


@pytest.mark.parametrize(
    ("scope_type", "scope_id"),
    [
        ("site", "south-1"),
        ("region", "north-1"),
    ],
)
def test_physical_renewable_rejects_weather_forecast_for_wrong_scope(
    scope_type: str,
    scope_id: str,
):
    """A weather result for another site or scope must not drive this asset."""
    from ele_trading.forecasting.renewable_forecast import (
        RenewablePowerForecastModel,
    )

    request = _request("wind_power")
    request.data = {
        "weather_variable": "wind_speed",
        "weather_forecast": _weather_result(
            request,
            weather_variable="wind_speed",
            unit="m/s",
            scope_type=scope_type,
            scope_id=scope_id,
        ),
    }

    with pytest.raises(ValueError, match="scope"):
        RenewablePowerForecastModel(
            target="wind_power",
            mode="physical",
            capacity_by_scope={("site", "north-1"): 5.0},
        ).forecast(request)


@pytest.mark.parametrize(
    (
        "target",
        "requested_variable",
        "result_variable",
        "result_unit",
    ),
    [
        ("wind_power", "wind_speed", "temperature", "degC"),
        ("wind_power", "wind_speed", "wind_speed", "degC"),
        ("pv_power", "irradiance", "wind_speed", "m/s"),
        ("pv_power", "irradiance", "irradiance", "degC"),
    ],
)
def test_physical_renewable_rejects_wrong_forecast_variable_or_unit(
    target: str,
    requested_variable: str,
    result_variable: str,
    result_unit: str,
):
    """Temperature, wind, or wrong-unit results must not be reinterpreted."""
    from ele_trading.forecasting.renewable_forecast import (
        RenewablePowerForecastModel,
    )

    request = _request(target)
    request.data = {
        "weather_variable": requested_variable,
        "weather_forecast": _weather_result(
            request,
            weather_variable=result_variable,
            unit=result_unit,
        ),
    }
    if target == "pv_power":
        request.data["site_timezone"] = "Asia/Shanghai"

    with pytest.raises(ValueError, match="weather_variable|unit"):
        RenewablePowerForecastModel(
            target=target,
            mode="physical",
            capacity_by_scope={("site", "north-1"): 5.0},
        ).forecast(request)


@pytest.mark.parametrize("weather_variable", [None, "temperature"])
def test_physical_renewable_requires_expected_request_weather_variable(
    weather_variable: str | None,
):
    """The renewable request must explicitly name its physical input."""
    from ele_trading.forecasting.renewable_forecast import (
        RenewablePowerForecastModel,
    )

    request = _request("wind_power")
    request.data = {
        "weather_forecast": _weather_result(
            request,
            weather_variable="wind_speed",
            unit="m/s",
        ),
    }
    if weather_variable is not None:
        request.data["weather_variable"] = weather_variable

    with pytest.raises(ValueError, match="weather_variable"):
        RenewablePowerForecastModel(
            target="wind_power",
            mode="physical",
            capacity_by_scope={("site", "north-1"): 5.0},
        ).forecast(request)


@pytest.mark.parametrize(
    ("target", "data_key", "weather_variable", "weather_unit"),
    [
        ("wind_power", "wind_speed", "wind_speed", None),
        ("wind_power", "wind_speed", "wind_speed", "degC"),
        ("pv_power", "irradiance", "irradiance", "m/s"),
    ],
)
def test_physical_renewable_explicit_series_requires_canonical_unit(
    target: str,
    data_key: str,
    weather_variable: str,
    weather_unit: str | None,
):
    """An explicit Series still needs a stable variable/unit declaration."""
    from ele_trading.forecasting.renewable_forecast import (
        RenewablePowerForecastModel,
    )

    request = _request(target)
    request.data = {
        data_key: pd.Series(
            [12.0, 12.0],
            index=_valid_times(request),
        ),
        "weather_variable": weather_variable,
        "feature_as_of": pd.Timestamp(
            "2026-07-01 09:45",
            tz="Asia/Shanghai",
        ),
    }
    if weather_unit is not None:
        request.data["weather_unit"] = weather_unit
    if target == "pv_power":
        request.data["site_timezone"] = "Asia/Shanghai"

    with pytest.raises(ValueError, match="weather_unit"):
        RenewablePowerForecastModel(
            target=target,
            mode="physical",
            capacity_by_scope={("site", "north-1"): 5.0},
        ).forecast(request)
