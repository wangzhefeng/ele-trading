"""价格基线与 ARIMA。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ele_trading.forecasting.price_forecast import SimplePriceForecaster, ARIMAForecaster

from tests.forecasting.helpers import _request, _valid_times


class TestSimplePriceForecaster:
    def test_basic_forecast(self):
        fc = SimplePriceForecaster()
        history = [300.0, 320.0, 280.0, 310.0, 350.0]
        result = fc.predict(history, horizon=6)
        assert result.horizon == 6
        assert len(result.point_forecast) == 6
        assert len(result.lower_quantile) == 6
        assert len(result.upper_quantile) == 6

    def test_empty_history_raises(self):
        fc = SimplePriceForecaster()
        with pytest.raises(ValueError, match='不能为空'):
            fc.predict([], horizon=3)

    def test_upper_ge_point(self):
        fc = SimplePriceForecaster()
        history = [300.0, 350.0, 280.0]
        result = fc.predict(history, horizon=4)
        for p, u in zip(result.point_forecast, result.upper_quantile):
            assert u >= p - 1e-12

    def test_lower_non_negative(self):
        fc = SimplePriceForecaster()
        history = [300.0, 320.0]
        result = fc.predict(history, horizon=4)
        for lo in result.lower_quantile:
            assert lo >= 0.0


class TestARIMAForecaster:
    def test_basic_fit_predict(self):
        """ARIMA fit + predict 基本流程。"""
        fc = ARIMAForecaster(order=(2, 0, 1))
        history = [300.0, 320.0, 280.0, 310.0, 350.0, 340.0, 360.0, 330.0, 310.0, 290.0]
        fc.fit(history)
        result = fc.predict(horizon=6)
        assert result.horizon == 6
        assert len(result.point_forecast) == 6
        assert len(result.lower_quantile) == 6
        assert len(result.upper_quantile) == 6

    def test_empty_history_raises(self):
        fc = ARIMAForecaster()
        with pytest.raises(ValueError, match='不能为空'):
            fc.fit([])

    def test_predict_before_fit_raises(self):
        fc = ARIMAForecaster()
        with pytest.raises(RuntimeError, match='Call fit'):
            fc.predict(horizon=5)

    def test_upper_ge_point_ge_lower(self):
        """上分位 >= 点预测 >= 下分位。"""
        fc = ARIMAForecaster(order=(1, 0, 0))
        history = [300 + 20 * np.sin(i * 0.3) for i in range(30)]
        fc.fit(history)
        result = fc.predict(horizon=6)
        for lo, p, hi in zip(result.lower_quantile, result.point_forecast, result.upper_quantile):
            assert hi >= p - 1e-10
            assert p >= lo - 1e-10

    def test_point_forecast_non_negative(self):
        """点预测应非负（已做 max(0, ...) 截断）。"""
        fc = ARIMAForecaster(order=(1, 0, 0))
        history = [300.0, 320.0, 280.0, 310.0, 350.0, 340.0, 360.0, 330.0, 310.0, 290.0]
        fc.fit(history)
        result = fc.predict(horizon=6)
        for p in result.point_forecast:
            assert p >= 0.0

    def test_output_matches_simple_interface(self):
        """ARIMAForecaster 与 SimplePriceForecaster 返回相同 ForecastOutput 结构。"""
        history = [300.0, 320.0, 280.0, 310.0, 350.0]
        simple = SimplePriceForecaster().predict(history, horizon=4)
        arima = ARIMAForecaster(order=(1, 0, 0))
        arima.fit(history)
        arima_result = arima.predict(horizon=4)
        assert simple.horizon == arima_result.horizon
        assert len(simple.point_forecast) == len(arima_result.point_forecast)
        assert len(simple.lower_quantile) == len(arima_result.lower_quantile)
        assert len(simple.upper_quantile) == len(arima_result.upper_quantile)


def test_price_scope_comes_from_request_data_not_horizon():
    """Using one horizon heuristic for day-ahead and real-time must fail."""
    from ele_trading.forecasting.price_forecast import PriceForecastModel

    index = pd.date_range(
        "2026-06-30 00:15",
        periods=96,
        freq="15min",
        tz="Asia/Shanghai",
    )
    model = PriceForecastModel(
        history_by_scope={
            "day_ahead_reference": pd.Series(300.0, index=index),
            "real_time_reference": pd.Series(450.0, index=index),
        },
        method="seasonal_naive",
    )

    day_ahead = model.forecast(
        _request(
            "price",
            data={"market_scope": "day_ahead_reference"},
        )
    )
    real_time = model.forecast(
        _request(
            "price",
            data={"market_scope": "real_time_reference"},
        )
    )

    assert day_ahead.point.tolist() == [300.0, 300.0]
    assert real_time.point.tolist() == [450.0, 450.0]
    assert day_ahead.unit == "CNY/MWh"


def test_price_forecast_rejects_missing_explicit_market_scope():
    """Guessing price scope from scope_id or frequency must remain impossible."""
    from ele_trading.forecasting.price_forecast import PriceForecastModel

    with pytest.raises(ValueError, match="market_scope"):
        PriceForecastModel(history_by_scope={}).forecast(
            _request("price")
        )


def test_price_monthly_seasonal_naive_outputs_requested_quantiles():
    """Dropping monthly support or quantile alignment must fail this scenario."""
    from ele_trading.forecasting.price_forecast import PriceForecastModel

    history_index = pd.date_range(
        "2025-01-01",
        periods=18,
        freq="MS",
        tz="Asia/Shanghai",
    )
    history = pd.Series(
        [100.0 + timestamp.month for timestamp in history_index],
        index=history_index,
    )
    request = _request(
        "price",
        scope_type="market",
        scope_id="mengxi",
        horizon=2,
        frequency="MS",
        issue_time=pd.Timestamp("2026-06-15", tz="Asia/Shanghai"),
        data={"market_scope": "mid_long_term"},
    )

    result = PriceForecastModel(
        history_by_scope={"mid_long_term": history},
        method="seasonal_naive",
    ).forecast(request)

    assert result.point.tolist() == [107.0, 108.0]
    assert result.point.index.equals(
        pd.date_range(
            "2026-07-01",
            periods=2,
            freq="MS",
            tz="Asia/Shanghai",
        )
    )
    assert tuple(result.quantiles) == (0.1, 0.9)
    assert all(result.quantiles[0.1] <= result.point)
    assert all(result.point <= result.quantiles[0.9])


def test_price_regression_baseline_preserves_trend():
    """Replacing regression with a flat overall mean must fail this forecast."""
    from ele_trading.forecasting.price_forecast import PriceForecastModel

    index = pd.date_range(
        "2026-06-30 08:00",
        periods=8,
        freq="15min",
        tz="Asia/Shanghai",
    )
    history = pd.Series(
        [100.0 + 2.0 * step for step in range(8)],
        index=index,
    )
    result = PriceForecastModel(
        history_by_scope={"real_time_reference": history},
        method="regression",
    ).forecast(
        _request(
            "price",
            issue_time=index[-1],
            data={"market_scope": "real_time_reference"},
        )
    )

    assert result.point.tolist() == pytest.approx([116.0, 118.0])
    assert result.model_version == "price-regression-v1"


def test_price_history_rejects_duplicate_time_axis():
    """Duplicate price timestamps must not silently select one observation."""
    from ele_trading.forecasting.price_forecast import PriceForecastModel

    history = pd.Series(
        [100.0, 110.0, 120.0],
        index=pd.DatetimeIndex(
            [
                "2026-07-01 09:30+08:00",
                "2026-07-01 09:45+08:00",
                "2026-07-01 09:45+08:00",
            ]
        ),
    )

    with pytest.raises(ValueError, match="duplicate"):
        PriceForecastModel(
            history_by_scope={"real_time_reference": history},
        ).forecast(
            _request(
                "price",
                data={"market_scope": "real_time_reference"},
            )
        )


def test_arima_adapter_runs_through_registry_generic_provider():
    """Keeping ARIMA on predict(horizon) only must fail generic resolution."""
    import numpy as np

    from ele_trading.forecasting.price_forecast import ARIMAForecastModel
    from ele_trading.forecasting.provider import ForecastProvider
    from ele_trading.forecasting.registry import ForecastModelRegistry

    history = pd.Series(
        [
            300.0 + 15.0 * np.sin(step * 0.3)
            for step in range(40)
        ],
        index=pd.date_range(
            "2026-07-01 00:00",
            periods=40,
            freq="15min",
            tz="Asia/Shanghai",
        ),
    )
    model = ARIMAForecastModel(
        history=history,
        order=(1, 0, 0),
        market_scope="real_time_reference",
    )
    registry = ForecastModelRegistry()
    registry.register(
        "price",
        "arima",
        model.model_version,
        model,
        default=True,
    )
    request = _request(
        "price",
        scope_type="market",
        scope_id="mengxi",
        data={"market_scope": "real_time_reference"},
        model_name="arima",
        model_version=model.model_version,
    )

    result = ForecastProvider(registry).forecast(request)

    assert result.request is request
    assert result.point.index.equals(_valid_times(request))
    assert tuple(result.quantiles) == (0.1, 0.9)
    assert all(result.quantiles[0.1] <= result.point)
    assert all(result.point <= result.quantiles[0.9])
    assert result.feature_as_of == history.index[-1]
    assert result.model_version == model.model_version
    assert "source:historical_price" in result.quality_flags


def test_arima_adapter_rejects_lookahead_or_frequency_mismatch():
    """A fitted ARIMA must not serve requests before or off its training grid."""
    from ele_trading.forecasting.price_forecast import ARIMAForecastModel

    history = pd.Series(
        range(20),
        index=pd.date_range(
            "2026-07-01 06:00",
            periods=20,
            freq="15min",
            tz="Asia/Shanghai",
        ),
        dtype=float,
    )
    model = ARIMAForecastModel(
        history=history,
        order=(1, 0, 0),
        market_scope="real_time_reference",
    )

    with pytest.raises(ValueError, match="issue_time"):
        model.forecast(
            _request(
                "price",
                issue_time=pd.Timestamp(
                    "2026-07-01 09:00",
                    tz="Asia/Shanghai",
                ),
                data={"market_scope": "real_time_reference"},
            )
        )
    with pytest.raises(ValueError, match="frequency"):
        model.forecast(
            _request(
                "price",
                frequency="h",
                issue_time=pd.Timestamp(
                    "2026-07-01 11:00",
                    tz="Asia/Shanghai",
                ),
                data={"market_scope": "real_time_reference"},
            )
        )
