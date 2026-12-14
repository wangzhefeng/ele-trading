"""两阶段优化与分位预测性能预算。"""

from __future__ import annotations

import time

import numpy as np
import pandas as pd
import pytest

from ele_trading.forecasting.contracts import ForecastRequest
from ele_trading.forecasting.lightgbm_provider import LightGBMTradingForecastProvider
from ele_trading.optimization.bess_model import BESSConfig
from ele_trading.optimization.solver import SolveStatus
from ele_trading.optimization.two_stage_cvar import solve_two_stage_cvar
from ele_trading.scenario.contracts import Scenario, ScenarioSet

from tests.backtest.price_history import TZ, _synthetic_history


@pytest.mark.slow
def test_perf_two_stage_96pt_20scenarios_under_30s():
    """性能基准：96 点 + 20 场景两阶段求解 ≤ 30s。"""
    rng = np.random.default_rng(5)
    index = pd.date_range(
        "2026-08-01 00:15", periods=96, freq="15min", tz=TZ
    )
    scenarios = []
    probabilities = {}
    for i in range(20):
        price = 400.0 + 100.0 * np.sin(np.arange(96) / 96 * 2 * np.pi)
        price = price + rng.normal(0.0, 30.0, 96)
        scenarios.append(
            Scenario(
                scenario_id=f"s{i}",
                probability=1.0 / 20,
                issue_time=pd.Timestamp("2026-08-01 00:00", tz=TZ),
                trajectories={
                    "price": pd.Series(price, index=index),
                    "load": pd.Series(np.full(96, 3.0), index=index),
                    "wind": pd.Series(np.full(96, 1.0), index=index),
                    "pv": pd.Series(np.full(96, 0.5), index=index),
                },
                seed=5,
                source_versions={
                    "price": "v1",
                    "load": "v1",
                    "wind": "v1",
                    "pv": "v1",
                },
            )
        )
        probabilities[i] = 1.0 / 20
    scenario_set = ScenarioSet(
        horizon=96,
        valid_time_index=index,
        units={
            "price": "CNY/MWh",
            "load": "MWh/period",
            "wind": "MWh/period",
            "pv": "MWh/period",
        },
        scenarios=tuple(scenarios),
    )
    started = time.perf_counter()
    result = solve_two_stage_cvar(
        scenario_set,
        bess_config=BESSConfig(
            soc0=5.0,
            soc_min=1.0,
            soc_max=10.0,
            p_ch_max=3.0,
            p_dis_max=3.0,
            eta_ch=0.95,
            eta_dis=0.95,
            dt=0.25,
        ),
        deviation_penalty_positive=1.0,
        deviation_penalty_negative=1.0,
    )
    elapsed = time.perf_counter() - started
    assert result.solve_status is SolveStatus.OPTIMAL, result.solve_status
    assert result.objective_value is not None
    assert elapsed <= 30.0, f"two-stage solve took {elapsed:.1f}s (>30s)"


@pytest.mark.slow
def test_perf_lightgbm_train_and_quantile_under_60s():
    """性能基准：LightGBM 训练 + 分位预测（单日 96 点）≤ 60s。"""
    history = _synthetic_history(30)
    request = ForecastRequest(
        target="price",
        scope_type="market",
        scope_id="single_settlement",
        horizon=96,
        frequency="15min",
        issue_time=pd.Timestamp("2026-06-24 00:00", tz=TZ),
        quantiles=(0.1, 0.9),
    )
    provider = LightGBMTradingForecastProvider(
        history, feature_as_of=history.index.max()
    )
    started = time.perf_counter()
    provider.forecast(request)  # 首次调用含全部训练
    elapsed = time.perf_counter() - started
    assert elapsed <= 60.0, f"lightgbm train+predict took {elapsed:.1f}s (>60s)"
