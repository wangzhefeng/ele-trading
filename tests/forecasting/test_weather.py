"""气象预报时点与基线。"""

from __future__ import annotations

import pandas as pd
import pytest

from tests.forecasting.helpers import _request


def test_weather_archive_selects_latest_vintage_not_after_issue_time():
    """Selecting a future or stale vintage must change the returned values."""
    from ele_trading.forecasting.weather_forecast import (
        ArchivedWeatherForecastAdapter,
        WeatherBaselineModel,
    )

    archive = ArchivedWeatherForecastAdapter()
    valid_times = pd.date_range(
        "2026-07-01 10:15",
        periods=2,
        freq="15min",
        tz="Asia/Shanghai",
    )
    archive.add(
        scope_type="site",
        scope_id="north-1",
        issue_time=pd.Timestamp("2026-07-01 09:00", tz="Asia/Shanghai"),
        values=pd.Series([21.0, 22.0], index=valid_times),
        unit="degC",
    )
    archive.add(
        scope_type="site",
        scope_id="north-1",
        issue_time=pd.Timestamp("2026-07-01 10:30", tz="Asia/Shanghai"),
        values=pd.Series([99.0, 99.0], index=valid_times),
        unit="degC",
    )

    result = WeatherBaselineModel(archive=archive).forecast(
        _request("weather")
    )

    assert result.point.tolist() == [21.0, 22.0]
    assert result.feature_as_of == pd.Timestamp(
        "2026-07-01 09:00",
        tz="Asia/Shanghai",
    )
    assert "source:archived" in result.quality_flags


def test_weather_persistence_is_deterministic_and_applies_configured_bias():
    """Dropping persistence state or bias correction must change the forecast."""
    from ele_trading.forecasting.weather_forecast import WeatherBaselineModel

    history = pd.Series(
        [18.0, 20.0],
        index=pd.date_range(
            "2026-07-01 09:30",
            periods=2,
            freq="15min",
            tz="Asia/Shanghai",
        ),
    )
    model = WeatherBaselineModel(
        history_by_scope={("site", "north-1"): history},
        baseline="persistence",
        bias_correction=1.5,
        unit_by_scope={("site", "north-1"): "degC"},
    )

    first = model.forecast(_request("weather"))
    second = model.forecast(_request("weather"))

    assert first.point.tolist() == [21.5, 21.5]
    assert second.point.equals(first.point)
    assert tuple(first.quantiles) == (0.1, 0.9)
    assert all(first.quantiles[0.1] == first.point)
    assert all(first.quantiles[0.9] == first.point)
    assert "baseline:persistence" in first.quality_flags
    assert "bias_corrected" in first.quality_flags


def test_weather_climatology_uses_matching_time_slots_only():
    """Replacing slot climatology with an overall mean must fail this forecast."""
    from ele_trading.forecasting.weather_forecast import WeatherBaselineModel

    index = pd.date_range(
        "2026-06-29 10:15",
        "2026-06-30 10:30",
        freq="15min",
        tz="Asia/Shanghai",
    )
    history = pd.Series(0.0, index=index)
    history.loc["2026-06-29 10:15"] = 10.0
    history.loc["2026-06-29 10:30"] = 20.0
    history.loc["2026-06-30 10:15"] = 12.0
    history.loc["2026-06-30 10:30"] = 22.0
    result = WeatherBaselineModel(
        history_by_scope={("site", "north-1"): history},
        baseline="climatology",
        unit_by_scope={("site", "north-1"): "degC"},
    ).forecast(_request("weather"))

    assert result.point.tolist() == [11.0, 21.0]
    assert "baseline:climatology" in result.quality_flags


def test_weather_baseline_rejects_missing_history_and_source():
    """Returning invented weather without a source must remain impossible."""
    from ele_trading.forecasting.weather_forecast import WeatherBaselineModel

    with pytest.raises(ValueError, match="weather history"):
        WeatherBaselineModel().forecast(_request("weather"))


def test_weather_history_rejects_unsorted_time_axis():
    """Using iloc on an unsorted history must not pick the wrong observation."""
    from ele_trading.forecasting.weather_forecast import WeatherBaselineModel

    history = pd.Series(
        [20.0, 19.0],
        index=pd.DatetimeIndex(
            [
                "2026-07-01 09:45+08:00",
                "2026-07-01 09:30+08:00",
            ]
        ),
    )

    with pytest.raises(ValueError, match="monotonic"):
        WeatherBaselineModel(
            history_by_scope={("site", "north-1"): history},
            unit_by_scope={("site", "north-1"): "degC"},
        ).forecast(_request("weather"))
