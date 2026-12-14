"""光伏与风电预测兼容接口。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ele_trading.forecasting.pv_forecast import PVPowerForecaster
from ele_trading.forecasting.wind_forecast import WindPowerForecaster


class TestPVPowerForecaster:
    def test_harmonic_fit_predict(self):
        """傅里叶谐波模式 fit + predict 基本流程。"""
        fc = PVPowerForecaster(mode='harmonic')
        idx = pd.date_range('2024-06-01', periods=72, freq='h')
        # 模拟日照曲线：白天有出力，夜间为 0
        hour = idx.hour
        output = pd.Series(
            np.where((hour >= 8) & (hour <= 17), 50.0 * np.sin(np.pi * (hour - 8) / 9), 0.0),
            index=idx,
        )
        fc.fit(output)
        result = fc.predict(horizon=24)
        assert result.horizon == 24
        assert len(result.point_forecast) == 24
        # 谐波拟合有截断误差；这条日照曲线的夜间出力应远小于日间峰值。
        power = np.asarray(result.point_forecast)
        assert np.all(power >= 0)
        assert np.max(power[8:18]) > 40
        assert np.max(np.r_[power[:6], power[19:]]) < 0.05 * np.max(power[8:18])

    def test_fit_requires_datetime_index(self):
        fc = PVPowerForecaster(mode='harmonic')
        with pytest.raises(TypeError):
            fc.fit(pd.Series([1.0, 2.0, 3.0]))

    def test_predict_before_fit_raises(self):
        fc = PVPowerForecaster(mode='harmonic')
        with pytest.raises(RuntimeError, match='Call fit'):
            fc.predict(horizon=5)

    def test_invalid_mode_raises(self):
        with pytest.raises(ValueError, match="mode must be"):
            PVPowerForecaster(mode='invalid')


class TestWindPowerForecaster:
    def test_statistical_fit_predict(self):
        """统计模式 fit + predict 基本流程。"""
        fc = WindPowerForecaster(mode='statistical', ar_lags=12)
        idx = pd.date_range('2024-01-01', periods=100, freq='h')
        rng = np.random.default_rng(42)
        output = pd.Series(
            np.clip(rng.normal(30, 15, 100), 0, 100),
            index=idx,
        )
        fc.fit(output)
        result = fc.predict(horizon=24)
        assert result.horizon == 24
        assert len(result.point_forecast) == 24

    def test_fit_needs_min_history(self):
        fc = WindPowerForecaster(mode='statistical', ar_lags=12)
        idx = pd.date_range('2024-01-01', periods=20, freq='h')
        output = pd.Series(np.ones(20), index=idx)
        with pytest.raises(ValueError, match='Need at least'):
            fc.fit(output)

    def test_predict_before_fit_raises(self):
        fc = WindPowerForecaster(mode='statistical')
        with pytest.raises(RuntimeError, match='Call fit'):
            fc.predict(horizon=5)

    def test_point_within_capacity(self):
        """预测值应在 [0, capacity] 区间内。"""
        fc = WindPowerForecaster(mode='statistical', ar_lags=12)
        idx = pd.date_range('2024-01-01', periods=80, freq='h')
        rng = np.random.default_rng(7)
        output = pd.Series(
            np.clip(rng.normal(40, 10, 80), 0, 80),
            index=idx,
        )
        fc.fit(output)
        result = fc.predict(horizon=12)
        cap = fc._capacity_mw
        for p in result.point_forecast:
            assert 0.0 <= p <= cap + 1e-10


def test_wind_compatibility_api_uses_height_shear_and_equivalent_hours():
    """Ignoring accepted wind physics parameters must not preserve output."""
    from ele_trading.forecasting.wind_forecast import WindPowerForecaster

    weather = pd.DataFrame(
        {"wind_speed": [4.0, 8.0, 12.0]},
        index=pd.date_range(
            "2026-07-01 10:00",
            periods=3,
            freq="h",
            tz="Asia/Shanghai",
        ),
    )
    low_hub = WindPowerForecaster(
        mode="physics",
        hub_height=10.0,
        wind_speed_ref_height=10.0,
        wind_shear_exp=0.2,
    ).forecast_from_weather(
        weather,
        capacity_mw=5.0,
        equiv_hours=2000.0,
    )
    high_hub = WindPowerForecaster(
        mode="physics",
        hub_height=100.0,
        wind_speed_ref_height=10.0,
        wind_shear_exp=0.2,
    ).forecast_from_weather(
        weather,
        capacity_mw=5.0,
        equiv_hours=2000.0,
    )
    low_equiv = WindPowerForecaster(
        mode="physics",
        hub_height=10.0,
        wind_speed_ref_height=10.0,
        wind_shear_exp=0.2,
    ).forecast_from_weather(
        weather,
        capacity_mw=5.0,
        equiv_hours=1000.0,
    )

    assert high_hub.point_forecast != pytest.approx(
        low_hub.point_forecast
    )
    assert low_equiv.point_forecast != pytest.approx(
        low_hub.point_forecast
    )


def test_pv_compatibility_api_rejects_unsupported_geometry_parameters():
    """Accepting latitude/longitude/tilt without using them must fail."""
    from ele_trading.forecasting.pv_forecast import PVPowerForecaster

    with pytest.raises(ValueError, match="not supported"):
        PVPowerForecaster(
            mode="physics",
            latitude=40.0,
            longitude=110.0,
        )
    with pytest.raises(ValueError, match="not supported"):
        PVPowerForecaster(
            mode="physics",
            tilt=30.0,
        )


def test_pv_compatibility_api_uses_equivalent_hours():
    """Ignoring equivalent-hours calibration must preserve the wrong output."""
    from ele_trading.forecasting.pv_forecast import PVPowerForecaster

    weather = pd.DataFrame(
        {"ghi": [200.0, 600.0, 1000.0]},
        index=pd.date_range(
            "2026-07-01 10:00",
            periods=3,
            freq="h",
            tz="Asia/Shanghai",
        ),
    )
    model = PVPowerForecaster(
        mode="physics",
        timezone="Asia/Shanghai",
    )

    low = model.forecast_from_weather(
        weather,
        capacity_mw=4.0,
        equiv_hours=1000.0,
    )
    high = model.forecast_from_weather(
        weather,
        capacity_mw=4.0,
        equiv_hours=3000.0,
    )

    assert low.point_forecast != pytest.approx(high.point_forecast)
