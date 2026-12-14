from __future__ import annotations

import pandas as pd

from ele_trading.forecasting.base import ForecastOutput


def test_build_trading_dataset_returns_market_snapshot():
    from ele_trading.data_provider.market_data import build_trading_case_dataset

    index = pd.date_range(
        "2025-01-01 00:00:00",
        periods=3,
        freq="h",
        tz="Asia/Shanghai",
    )
    load_df = pd.DataFrame(
        {
            "timestamp": index,
            "load_kw": [100.0, 120.0, 90.0],
            "quality_score": [1.0, 0.9, 1.0],
        }
    )
    pv_series = pd.Series([10.0, 20.0, 0.0], index=index, name="pv_kw")
    wind_series = pd.Series([5.0, 5.0, 5.0], index=index, name="wind_kw")
    prices = pd.DataFrame(
        {
            "timestamp": index,
            "buy_price": [0.5, 0.6, 0.4],
            "sell_price": [0.2, 0.2, 0.2],
        }
    )

    trading = build_trading_case_dataset(
        load_df,
        pv_series,
        wind_series,
        prices,
        market="mengxi",
        scope_type="portfolio",
        scope_id="fixture",
        as_of=index[-1],
        version="fixture-v1",
    )

    assert "price_forecast" in trading.frame.columns
    assert "scenario_id" in trading.frame.columns
    assert trading.version == "fixture-v1"


def test_renewable_forecaster_supports_precomputed_profile():
    from ele_trading.forecasting.renewable_forecast import RenewableForecaster

    fc = RenewableForecaster()
    result = fc.predict_from_profile([1.0, 2.0, 3.0], horizon=2)

    assert isinstance(result, ForecastOutput)
    assert result.horizon == 2
    assert result.point_forecast == [1.0, 2.0]
