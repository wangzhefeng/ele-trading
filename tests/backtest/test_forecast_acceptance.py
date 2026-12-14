"""滚动分位预测验收。"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ele_trading.forecasting.contracts import ForecastRequest
from ele_trading.forecasting.lightgbm_provider import LightGBMTradingForecastProvider
from ele_trading.forecasting.metrics import pinball_loss
from ele_trading.forecasting.seasonal_naive_provider import SeasonalNaiveTradingForecastProvider

from tests.backtest.price_history import TZ, _synthetic_history


_TEST_DAYS = [
    pd.Timestamp("2026-06-05 00:00", tz=TZ),
    pd.Timestamp("2026-06-06 00:00", tz=TZ),
    pd.Timestamp("2026-06-07 00:00", tz=TZ),
    pd.Timestamp("2026-06-08 00:00", tz=TZ),
]


def _day_slice(data: pd.DataFrame, day: pd.Timestamp) -> np.ndarray:
    start = day
    end = day + pd.Timedelta(hours=23, minutes=45)
    return data.loc[start:end, "p_real"].to_numpy(dtype=float)


def _walk_forward_pinball(model: str) -> float:
    """walk-forward：逐日训练（≤ 决策日历史）→ 预测 → pinball 聚合。"""
    total_loss = 0.0
    n_points = 0
    for day in _TEST_DAYS:
        history = _synthetic_history(
            int((day - pd.Timestamp("2026-05-25", tz=TZ)).days) + 1
        ).iloc[:-96]
        feature_as_of = history.index.max()
        request = ForecastRequest(
            target="price",
            scope_type="market",
            scope_id="single_settlement",
            horizon=96,
            frequency="15min",
            issue_time=day,
            quantiles=(0.1, 0.9),  # naive 只支持双分位；点预测取中位数
        )
        if model == "lightgbm":
            provider = LightGBMTradingForecastProvider(
                history, feature_as_of=feature_as_of
            )
        else:
            provider = SeasonalNaiveTradingForecastProvider(
                history, feature_as_of=feature_as_of
            )
        result = provider.forecast(request)
        actual = _day_slice(
            _synthetic_history(15), day
        )  # 真值来自完整生成过程
        metric = pinball_loss(
            actual,
            result.point.to_numpy(dtype=float),
            quantile=0.5,
            unit="CNY/MWh",
            grain="15min",
        )
        total_loss += metric.value * len(actual)
        n_points += len(actual)
    return total_loss / n_points


def test_walk_forward_lightgbm_beats_seasonal_naive_pinball():
    """walk-forward pinball loss 低于 seasonal-naive 基线。"""
    naive_loss = _walk_forward_pinball("seasonal_naive")
    lgbm_loss = _walk_forward_pinball("lightgbm")
    # 周末效应使 naive 系统性偏离；LightGBM 学习周末标志应显著更优
    assert lgbm_loss < naive_loss * 0.6
