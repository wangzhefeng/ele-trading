"""预测提供器与时点约束。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ele_trading.forecasting.contracts import ForecastRequest
from ele_trading.forecasting.load_forecast import LoadForecaster
from ele_trading.forecasting.price_forecast import SimplePriceForecaster
from ele_trading.forecasting.provider import SimpleForecastProvider, assert_no_future_info

from tests.forecasting.helpers import _request


def _price_history() -> pd.Series:
    index = pd.date_range(
        end=pd.Timestamp("2026-06-30 23:45", tz="Asia/Shanghai"),
        periods=96,
        freq="15min",
    )
    return pd.Series(300.0, index=index)


class TestForecastProvider:
    def test_price_forecast(self):
        """Provider should return valid price forecast."""
        price_forecaster = SimplePriceForecaster()
        load_forecaster = LoadForecaster()
        provider = SimpleForecastProvider(
            price_forecaster,
            load_forecaster,
            default_history_prices=_price_history(),
        )
        request = ForecastRequest(
            target="price",
            scope_type="market",
            scope_id="dayah",
            horizon=96,
            frequency="15min",
            issue_time=pd.Timestamp(
                "2026-07-01 00:00",
                tz="Asia/Shanghai",
            ),
            quantiles=(0.05, 0.95),
        )

        result = provider.get_price_forecast(request)
        assert result.request is request
        assert result.unit == "CNY/MWh"
        assert len(result.point) == 96
        assert all(result.quantiles[0.05] <= result.point)
        assert all(result.point <= result.quantiles[0.95])

    def test_load_forecast(self):
        """Provider should return valid load forecast."""
        price_forecaster = SimplePriceForecaster()
        load_forecaster = LoadForecaster()

        # Fit load forecaster
        dates = pd.date_range(
            "2026-01-01",
            periods=30 * 96,
            freq="15min",
            tz="Asia/Shanghai",
        )
        hour = dates.hour + dates.minute / 60
        load = 100 + 20 * np.sin(2 * np.pi * hour / 24)
        load_series = pd.Series(load, index=dates)
        load_forecaster.fit(load_series)

        provider = SimpleForecastProvider(price_forecaster, load_forecaster)
        request = ForecastRequest(
            target="load",
            scope_type="market",
            scope_id="dayah_open",
            horizon=96,
            frequency="15min",
            issue_time=pd.Timestamp(
                "2026-07-01 00:00",
                tz="Asia/Shanghai",
            ),
            quantiles=(0.1, 0.9),
        )
        result = provider.get_load_forecast(request)

        assert result.request is request
        assert result.unit == "MWh/period"
        assert len(result.point) == 96
        assert tuple(result.quantiles) == (0.1, 0.9)

    def test_forecast_contract_assertions(self):
        """ForecastResult should satisfy contract assertions (§14.1)."""
        price_forecaster = SimplePriceForecaster()
        load_forecaster = LoadForecaster()
        provider = SimpleForecastProvider(
            price_forecaster,
            load_forecaster,
            default_history_prices=_price_history(),
        )
        request = ForecastRequest(
            target="price",
            scope_type="market",
            scope_id="real",
            horizon=96,
            frequency="15min",
            issue_time=pd.Timestamp(
                "2026-07-01 00:00",
                tz="Asia/Shanghai",
            ),
            quantiles=(0.05, 0.95),
        )

        result = provider.get_price_forecast(request)

        # Length = horizon
        assert len(result.point) == 96

        # lower ≤ point ≤ upper
        assert all(result.quantiles[0.05] <= result.point)
        assert all(result.point <= result.quantiles[0.95])

        # issue_time present
        assert result.request.issue_time is not None

        # No NaN
        assert not result.point.isna().any()


class TestForecastIssueTime:
    def test_issue_time_injectable(self):
        """显式 issue_time 应透传到 ForecastResult（§4.1 幂等可复现）。"""
        provider = SimpleForecastProvider(
            SimplePriceForecaster(),
            LoadForecaster(),
            default_history_prices=_price_history(),
        )
        issue = pd.Timestamp(
            "2026-07-01 00:00",
            tz="Asia/Shanghai",
        )
        request = ForecastRequest(
            target="price",
            scope_type="market",
            scope_id="dayah",
            horizon=96,
            frequency="15min",
            issue_time=issue,
        )
        result = provider.get_price_forecast(request)
        assert result.request.issue_time == issue

    def test_no_future_info_rejected(self):
        """issue_time 晚于决策时刻时应报错（§4.1 无前瞻约束）。"""
        provider = SimpleForecastProvider(
            SimplePriceForecaster(),
            LoadForecaster(),
            default_history_prices=_price_history(),
        )
        result = provider.get_price_forecast(
            ForecastRequest(
                target="price",
                scope_type="market",
                scope_id="dayah",
                horizon=96,
                frequency="15min",
                issue_time=pd.Timestamp(
                    "2026-07-01 12:00",
                    tz="Asia/Shanghai",
                ),
            )
        )
        with pytest.raises(ValueError, match="future"):
            assert_no_future_info(
                result,
                pd.Timestamp(
                    "2026-07-01 00:00",
                    tz="Asia/Shanghai",
                ),
            )
        # 不晚于决策时刻时放行
        assert_no_future_info(
            result,
            pd.Timestamp(
                "2026-07-01 13:00",
                tz="Asia/Shanghai",
            ),
        )


@pytest.mark.parametrize(
    "history",
    [
        None,
        pd.Series(
            [],
            index=pd.DatetimeIndex([], tz="Asia/Shanghai"),
            dtype=float,
        ),
    ],
)
def test_simple_provider_rejects_missing_or_empty_price_history(history):
    """A hidden flat-300 default must not produce an untraceable forecast."""
    from ele_trading.forecasting.price_forecast import SimplePriceForecaster
    from ele_trading.forecasting.provider import SimpleForecastProvider

    provider = SimpleForecastProvider(
        SimplePriceForecaster(),
        None,
        default_history_prices=history,
    )

    with pytest.raises(ValueError, match="price history"):
        provider.get_price_forecast(
            _request(
                "price",
                scope_type="market",
                scope_id="day_ahead_reference",
            )
        )


def test_simple_provider_uses_actual_price_history_as_of():
    """Replacing the last participating history time with request time must fail."""
    from ele_trading.forecasting.price_forecast import SimplePriceForecaster
    from ele_trading.forecasting.provider import SimpleForecastProvider

    history = pd.Series(
        [280.0, 300.0, 320.0],
        index=pd.date_range(
            "2026-07-01 09:15",
            periods=3,
            freq="15min",
            tz="Asia/Shanghai",
        ),
    )
    result = SimpleForecastProvider(
        SimplePriceForecaster(),
        None,
        default_history_prices=history,
    ).get_price_forecast(
        _request(
            "price",
            scope_type="market",
            scope_id="day_ahead_reference",
        )
    )

    assert result.feature_as_of == history.index[-1]
    assert "source:historical_price" in result.quality_flags


def test_simple_provider_load_validates_fitted_history_axis():
    """The compatibility path must not recurse hourly fit state at 15 minutes."""
    from ele_trading.forecasting.load_forecast import LoadForecaster
    from ele_trading.forecasting.provider import SimpleForecastProvider

    history = pd.Series(
        range(30),
        index=pd.date_range(
            "2026-06-30 04:00",
            periods=30,
            freq="h",
            tz="Asia/Shanghai",
        ),
        dtype=float,
    )
    provider = SimpleForecastProvider(
        None,
        LoadForecaster(ar_lags=4).fit(history),
    )

    with pytest.raises(ValueError, match="frequency"):
        provider.get_load_forecast(
            _request(
                "load",
                frequency="15min",
                issue_time=pd.Timestamp(
                    "2026-07-02 00:00",
                    tz="Asia/Shanghai",
                ),
            )
        )
