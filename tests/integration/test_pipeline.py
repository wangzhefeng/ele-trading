"""交易编排与逐日回测。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ele_trading.markets.single_settlement.mode import SINGLE_SETTLEMENT_MODE


pytestmark = pytest.mark.integration


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_orchestrator_runs_injected_single_settlement_chain_with_trace():
    """Skipping an injected stage or its version would make the pipeline opaque."""
    from ele_trading.forecasting.contracts import (
        ForecastRequest,
        ForecastResult,
    )
    from ele_trading.scenario.joint_builder import build_joint_scenarios
    from ele_trading.markets.single_settlement.config_loader import load_market_config
    from ele_trading.domain.contracts import PositionState
    from ele_trading.trading.orchestrator import TradingOrchestrator

    events: list[str] = []

    class StaticDataProvider:
        def get_position_state(self, decision_time, valid_time_index):
            events.append("position")
            return PositionState(
                as_of=decision_time,
                q_long=pd.Series(1.0, index=valid_time_index),
                p_long=pd.Series(300.0, index=valid_time_index),
                monthly_positions={"2026-07": 4.0},
                budget_remaining=10_000.0,
                risk_exposure=0.0,
                source_version="position-v1",
            )

    class StaticForecastProvider:
        def forecast(self, request: ForecastRequest) -> ForecastResult:
            events.append(f"forecast:{request.target}")
            values = {
                "price": [200.0, 250.0, 500.0, 600.0],
                "load": [3.0, 3.0, 3.0, 3.0],
                "wind_power": [0.0, 0.0, 0.0, 0.0],
                "pv_power": [0.0, 0.0, 0.0, 0.0],
            }[request.target]
            unit = (
                "CNY/MWh"
                if request.target == "price"
                else "MWh/period"
            )
            index = pd.date_range(
                request.issue_time + pd.Timedelta(minutes=15),
                periods=request.horizon,
                freq=request.frequency,
            )
            point = pd.Series(values[: request.horizon], index=index)
            return ForecastResult(
                request=request,
                point=point,
                quantiles={
                    0.1: point - (20.0 if request.target == "price" else 0.1),
                    0.9: point + (20.0 if request.target == "price" else 0.1),
                },
                unit=unit,
                model_version=f"{request.target}-v1",
                feature_as_of=request.issue_time,
            )

    def recording_scenario_builder(*args, **kwargs):
        events.append("scenario")
        return build_joint_scenarios(*args, **kwargs)

    config = load_market_config(
        PROJECT_ROOT / "configs" / "markets" / "single_settlement.yaml"
    )
    config.scenario.scenario_count = 2
    bess = {
        "p_bcmax": 2.0,
        "p_bdmax": 2.0,
        "p_bceff": 0.95,
        "p_bdeff": 0.95,
        "socmin": 1.0,
        "socmax": 5.0,
        "socini": 3.0,
        "cap": 4.0,
    }
    orchestrator = TradingOrchestrator(
        data_provider=StaticDataProvider(),
        forecast_provider=StaticForecastProvider(),
        forecast_registry="registry-v1",
        scenario_builder=recording_scenario_builder,
        market_mode=SINGLE_SETTLEMENT_MODE,
        config=config,
        bess=bess,
        config_version="config-v1",
    )
    result = orchestrator.run(
        decision_time=pd.Timestamp(
            "2026-07-01 00:00",
            tz="Asia/Shanghai",
        ),
        actual_load=np.full(4, 3.0),
        actual_price=np.array([210.0, 260.0, 510.0, 620.0]),
        intraday_start=2,
    )

    assert events == [
        "position",
        "forecast:price",
        "forecast:price",
        "forecast:load",
        "forecast:wind_power",
        "forecast:pv_power",
        "scenario",
        "forecast:price",
        "forecast:load",
        "forecast:wind_power",
        "forecast:pv_power",
        "scenario",
    ]
    assert result.intraday_plan.executed_prefix.equals(
        result.day_ahead_plan.resource_schedule.iloc[:2]
    )
    assert result.settlement_report.trace.config_version == "config-v1"
    assert (
        result.settlement_report.trace.input_versions["position"]
        == "position-v1"
    )


def test_walk_forward_backtest_keeps_actuals_out_of_production_forecasts():
    """Only the labeled oracle may turn future actual values into decisions."""
    from ele_trading.forecasting.contracts import (
        ForecastRequest,
        ForecastResult,
    )
    from ele_trading.scenario.joint_builder import build_joint_scenarios
    from ele_trading.backtest.backtest import run_walk_forward_backtest
    from ele_trading.markets.single_settlement.config_loader import load_market_config
    from ele_trading.domain.contracts import PositionState
    from ele_trading.trading.orchestrator import TradingOrchestrator

    forecast_requests: list[ForecastRequest] = []

    class PositionProvider:
        def get_position_state(self, decision_time, valid_time_index):
            return PositionState(
                as_of=decision_time,
                q_long=pd.Series(1.0, index=valid_time_index),
                p_long=pd.Series(300.0, index=valid_time_index),
                source_version="position-v1",
            )

    class ArchivedForecastProvider:
        def forecast(self, request: ForecastRequest) -> ForecastResult:
            forecast_requests.append(request)
            values = {
                "price": [200.0, 250.0, 500.0, 600.0],
                "load": [3.0, 3.0, 3.0, 3.0],
                "wind_power": [0.0, 0.0, 0.0, 0.0],
                "pv_power": [0.0, 0.0, 0.0, 0.0],
            }[request.target]
            index = pd.date_range(
                request.issue_time + pd.Timedelta(minutes=15),
                periods=request.horizon,
                freq=request.frequency,
            )
            point = pd.Series(values[: request.horizon], index=index)
            spread = 20.0 if request.target == "price" else 0.1
            return ForecastResult(
                request=request,
                point=point,
                quantiles={0.1: point - spread, 0.9: point + spread},
                unit=(
                    "CNY/MWh"
                    if request.target == "price"
                    else "MWh/period"
                ),
                model_version=f"{request.target}-archive-v1",
                feature_as_of=request.issue_time,
            )

    config = load_market_config(
        PROJECT_ROOT / "configs" / "markets" / "single_settlement.yaml"
    )
    config.scenario.scenario_count = 2
    config.scenario.scenario_cvar_weight = 0.2
    orchestrator = TradingOrchestrator(
        data_provider=PositionProvider(),
        forecast_provider=ArchivedForecastProvider(),
        forecast_registry="archive-v1",
        scenario_builder=build_joint_scenarios,
        market_mode=SINGLE_SETTLEMENT_MODE,
        config=config,
        bess={
            "p_bcmax": 2.0,
            "p_bdmax": 2.0,
            "p_bceff": 0.95,
            "p_bdeff": 0.95,
            "socmin": 1.0,
            "socmax": 5.0,
            "socini": 3.0,
            "cap": 4.0,
        },
        config_version="config-v1",
    )
    decision_time = pd.Timestamp(
        "2026-07-01 00:00",
        tz="Asia/Shanghai",
    )
    daily_actuals = pd.DataFrame(
        {
            "Q_real_load": [3.0, 3.0, 3.0, 3.0],
            "p_real": [210.0, 260.0, 510.0, 620.0],
        }
    )

    report = run_walk_forward_backtest(
        {decision_time: daily_actuals},
        orchestrator=orchestrator,
        intraday_start=2,
        risk_aware_weight=0.5,
    )

    assert {
        "strategy_cost",
        "no_storage_cost",
        "deterministic_cost",
        "risk_aware_cost",
        "oracle_cost",
    }.issubset(report.columns)
    assert all("rule_version" in request.data for request in forecast_requests)
    assert all(
        not any(key in {"actual", "actuals", "realized"} for key in request.data)
        for request in forecast_requests
    )
    assert all(
        "price_role" in request.data
        for request in forecast_requests
        if request.target == "price"
    )
    assert all(
        request.issue_time <= decision_time + pd.Timedelta(minutes=30)
        for request in forecast_requests
    )
    assert len(forecast_requests) == 27
