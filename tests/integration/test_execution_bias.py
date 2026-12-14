"""执行偏差与日内重调度。"""

from __future__ import annotations

import numpy as np
import pandas.testing as pdt
import pytest

from ele_trading.markets.single_settlement.mode import SINGLE_SETTLEMENT_MODE
from ele_trading.operations.execution_bias import ExecutionBiasEstimator
from ele_trading.scenario.joint_builder import build_joint_scenarios
from ele_trading.trading.orchestrator import TradingOrchestrator

from tests.trading.providers import (
    CONFIG_YAML,
    DECISION_TIME,
    BESS,
    FixedPositionProvider,
    FixedForecastProvider,
)


pytestmark = pytest.mark.integration


def _run(estimator: ExecutionBiasEstimator | None = None):
    config = SINGLE_SETTLEMENT_MODE.load_config(CONFIG_YAML)
    config.scenario.scenario_count = 2
    orchestrator = TradingOrchestrator(
        data_provider=FixedPositionProvider(),
        forecast_provider=FixedForecastProvider(),
        forecast_registry="registry-v1",
        scenario_builder=build_joint_scenarios,
        market_mode=SINGLE_SETTLEMENT_MODE,
        config=config,
        bess=BESS,
        config_version="config-v1",
        execution_bias_estimator=estimator,
    )
    return orchestrator.run(
        decision_time=DECISION_TIME,
        actual_load=np.full(4, 3.0),
        actual_price=np.array([210.0, 240.0, 490.0, 610.0]),
        intraday_start=2,
    )


def test_unavailable_execution_bias_preserves_intraday_schedule_and_records_status():
    baseline = _run()
    estimator = ExecutionBiasEstimator(window=8, min_samples=4)

    result = _run(estimator)

    pdt.assert_frame_equal(
        result.intraday_plan.schedule.resource_schedule,
        baseline.intraday_plan.schedule.resource_schedule,
    )
    trace = result.intraday_plan.schedule.decision_trace
    assert trace is not None
    assert trace.diagnostics["execution_bias.available"] == "false"
    assert trace.diagnostics["execution_bias.sample_count"] == "0"
    assert estimator.constraint_tightening().sample_count == 0


def test_persistent_shortfall_tightens_intraday_power_limit():
    estimator = ExecutionBiasEstimator(
        window=8,
        min_samples=2,
        tightening_sigma=0.0,
    )
    for _ in range(2):
        estimator.record_power(planned_mw=2.0, actual_mw=1.5)

    result = _run(estimator)

    assert result.intraday_plan.schedule.resource_schedule["p_discharge"].max() <= 1.5 + 1e-9
    trace = result.intraday_plan.schedule.decision_trace
    assert trace is not None
    assert trace.diagnostics["execution_bias.available"] == "true"
    assert trace.diagnostics["execution_bias.power_derate_mw"] == "0.5"


def test_positive_execution_bias_never_expands_physical_limits():
    estimator = ExecutionBiasEstimator(
        window=8,
        min_samples=2,
        tightening_sigma=0.0,
    )
    for _ in range(2):
        estimator.record_power(planned_mw=1.5, actual_mw=2.0)

    result = _run(estimator)

    assert result.intraday_plan.schedule.resource_schedule["p_discharge"].max() <= BESS["p_bdmax"]
    trace = result.intraday_plan.schedule.decision_trace
    assert trace is not None
    assert trace.diagnostics["execution_bias.power_derate_mw"] == "0"
