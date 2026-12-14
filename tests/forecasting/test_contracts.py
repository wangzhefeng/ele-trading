"""预测请求与结果契约。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest


def _forecast_valid_index(request) -> pd.DatetimeIndex:
    return pd.date_range(
        request.issue_time,
        periods=request.horizon + 1,
        freq=request.frequency,
    )[1:]


def _forecast_request(**overrides):
    from ele_trading.forecasting.contracts import ForecastRequest

    values = {
        "target": "price",
        "scope_type": "market",
        "scope_id": "mengxi",
        "horizon": 3,
        "frequency": "15min",
        "issue_time": pd.Timestamp("2026-07-01 00:00", tz="Asia/Shanghai"),
        "quantiles": (0.1, 0.9),
    }
    values.update(overrides)
    return ForecastRequest(**values)


def _forecast_result(**overrides):
    from ele_trading.forecasting.contracts import ForecastResult

    request = overrides.pop("request", _forecast_request())
    index = _forecast_valid_index(request)
    values = {
        "request": request,
        "point": pd.Series([300.0, 310.0, 320.0], index=index),
        "quantiles": {
            0.1: pd.Series([280.0, 290.0, 300.0], index=index),
            0.9: pd.Series([320.0, 330.0, 340.0], index=index),
        },
        "unit": "CNY/MWh",
        "model_version": "simple-price-v1",
        "feature_as_of": request.issue_time,
        "quality_flags": (),
    }
    values.update(overrides)
    return ForecastResult(**values)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("target", ""),
        ("scope_type", " "),
        ("scope_id", ""),
    ],
)
def test_forecast_request_rejects_empty_identity_fields(field: str, value: str):
    """Removing identity validation must allow an untraceable forecast request."""
    with pytest.raises(ValueError, match=field):
        _forecast_request(**{field: value})


@pytest.mark.parametrize(
    "quantiles",
    [
        (0.1, 0.1),
        (0.9, 0.1),
        (0.0, 0.9),
        (0.1, 1.0),
    ],
)
def test_forecast_request_rejects_invalid_quantiles(quantiles: tuple[float, ...]):
    """Duplicate, unordered, or boundary quantiles must not enter a request."""
    with pytest.raises(ValueError, match="quantiles"):
        _forecast_request(quantiles=quantiles)


@pytest.mark.parametrize(
    "issue_time",
    [
        pd.NaT,
        pd.Timestamp("2026-07-01 00:00"),
    ],
)
def test_forecast_request_rejects_invalid_or_naive_issue_time(issue_time):
    """NaT or timezone-naive issue times must not define a forecast vintage."""
    with pytest.raises(ValueError, match="issue_time"):
        _forecast_request(issue_time=issue_time)


@pytest.mark.parametrize("frequency", ["-15min", "0min"])
def test_forecast_request_rejects_non_forward_frequency(frequency: str):
    """A forecast grid must advance strictly beyond its issue time."""
    with pytest.raises(ValueError, match="frequency"):
        _forecast_request(frequency=frequency)


def test_valid_time_index_repeats_anchored_offset_without_skipping():
    """An anchored offset starts at the next anchor and advances one anchor at a time."""
    from ele_trading.forecasting.contracts import _valid_time_index

    request = _forecast_request(
        issue_time=pd.Timestamp(
            "2026-07-15 10:30",
            tz="Asia/Shanghai",
        ),
        frequency="MS",
    )

    assert _valid_time_index(request).equals(
        pd.DatetimeIndex(
            [
                pd.Timestamp("2026-08-01 10:30", tz="Asia/Shanghai"),
                pd.Timestamp("2026-09-01 10:30", tz="Asia/Shanghai"),
                pd.Timestamp("2026-10-01 10:30", tz="Asia/Shanghai"),
            ]
        )
    )


def test_forecast_result_accepts_aligned_finite_ordered_series():
    result = _forecast_result()

    assert result.request.target == "price"
    assert result.point.tolist() == [300.0, 310.0, 320.0]
    assert tuple(result.quantiles) == (0.1, 0.9)


@pytest.mark.parametrize("failure", ["length", "index"])
def test_forecast_result_rejects_misaligned_quantiles(failure: str):
    """Changing a quantile horizon or valid-time index must invalidate the result."""
    request = _forecast_request()
    index = pd.date_range(request.issue_time, periods=3, freq=request.frequency)
    bad_index = index[:2] if failure == "length" else index + pd.Timedelta(minutes=15)
    bad_values = [280.0, 290.0] if failure == "length" else [280.0, 290.0, 300.0]

    with pytest.raises(ValueError, match="align"):
        _forecast_result(
            request=request,
            quantiles={
                0.1: pd.Series(bad_values, index=bad_index),
                0.9: pd.Series([320.0, 330.0, 340.0], index=index),
            },
        )


@pytest.mark.parametrize("bad_value", [np.nan, np.inf, "not-numeric"])
def test_forecast_result_rejects_non_finite_or_non_numeric_points(bad_value):
    """A non-numeric or non-finite point value must never reach optimization."""
    request = _forecast_request()
    index = pd.date_range(request.issue_time, periods=3, freq=request.frequency)

    with pytest.raises(ValueError, match="finite numeric"):
        _forecast_result(
            request=request,
            point=pd.Series([300.0, bad_value, 320.0], index=index),
        )


def test_forecast_result_rejects_crossed_quantile_bands():
    """Lower quantiles exceeding upper quantiles must be rejected."""
    request = _forecast_request()
    index = _forecast_valid_index(request)

    with pytest.raises(ValueError, match="ordered"):
        _forecast_result(
            request=request,
            quantiles={
                0.1: pd.Series([280.0, 350.0, 300.0], index=index),
                0.9: pd.Series([320.0, 330.0, 340.0], index=index),
            },
        )


def test_forecast_result_rejects_future_features():
    """Moving feature_as_of beyond issue_time must expose future information."""
    request = _forecast_request()

    with pytest.raises(ValueError, match="feature_as_of"):
        _forecast_result(
            request=request,
            feature_as_of=request.issue_time + pd.Timedelta(minutes=1),
        )


@pytest.mark.parametrize(
    "feature_as_of",
    [
        pd.NaT,
        pd.Timestamp("2026-07-01 00:00"),
    ],
)
def test_forecast_result_rejects_invalid_or_naive_feature_as_of(feature_as_of):
    """NaT or timezone-naive feature cutoffs must not bypass no-lookahead."""
    with pytest.raises(ValueError, match="feature_as_of"):
        _forecast_result(feature_as_of=feature_as_of)


@pytest.mark.parametrize(
    "mutation",
    [
        "range",
        "unordered",
        "duplicate",
        "naive",
        "wrong_interval",
    ],
)
def test_forecast_result_rejects_invalid_valid_time_index(mutation: str):
    """Point and quantile values require the exact request valid-time grid."""
    request = _forecast_request()
    index = _forecast_valid_index(request)
    if mutation == "range":
        bad_index = pd.RangeIndex(request.horizon)
    elif mutation == "unordered":
        bad_index = index[::-1]
    elif mutation == "duplicate":
        bad_index = pd.DatetimeIndex([index[0], index[0], index[2]])
    elif mutation == "naive":
        bad_index = index.tz_localize(None)
    else:
        bad_index = pd.date_range(
            request.issue_time + pd.Timedelta(minutes=30),
            periods=request.horizon,
            freq="30min",
        )

    with pytest.raises(ValueError, match="valid-time"):
        _forecast_result(
            request=request,
            point=pd.Series([300.0, 310.0, 320.0], index=bad_index),
            quantiles={
                0.1: pd.Series([280.0, 290.0, 300.0], index=bad_index),
                0.9: pd.Series([320.0, 330.0, 340.0], index=bad_index),
            },
        )


def test_simple_provider_consumes_request_and_returns_versioned_result():
    """Reverting the provider to market/horizon arguments must break the request API."""
    from ele_trading.forecasting.price_forecast import SimplePriceForecaster
    from ele_trading.forecasting.provider import SimpleForecastProvider

    request = _forecast_request(quantiles=(0.05, 0.95))
    history = pd.Series(
        [280.0, 300.0, 320.0],
        index=pd.date_range(
            "2026-06-30 23:15",
            periods=3,
            freq="15min",
            tz="Asia/Shanghai",
        ),
    )
    provider = SimpleForecastProvider(
        price_forecaster=SimplePriceForecaster(),
        load_forecaster=None,
        default_history_prices=history,
    )

    result = provider.get_price_forecast(request)

    assert result.request is request
    assert result.model_version == "SimplePriceForecaster"
    assert result.feature_as_of == history.index[-1]
    assert result.point.index.equals(_forecast_valid_index(request))
    assert tuple(result.quantiles) == request.quantiles
