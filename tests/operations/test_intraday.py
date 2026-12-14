"""日内滚动与失败回退。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from ele_trading.markets.single_settlement.mode import SINGLE_SETTLEMENT_MODE


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_intraday_failure_freezes_prefix_and_clips_last_feasible_plan():
    """A failed solve must not rewrite history or execute an unsafe fallback."""
    from ele_trading.markets.single_settlement.config_loader import load_market_config
    from ele_trading.operations.day_ahead_coupled import (
        solve_day_ahead_operational,
    )
    from ele_trading.operations.intraday_rolling import (
        solve_intraday_rolling,
    )

    class FailingSolver:
        def actualSolve(self, model, **kwargs):
            raise RuntimeError("forced solver failure")

    config = load_market_config(
        PROJECT_ROOT / "configs" / "markets" / "single_settlement.yaml"
    )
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
    previous = solve_day_ahead_operational(
        np.full(4, 3.0),
        np.array([100.0, 100.0, 500.0, 500.0]),
        bess,
        config,
    )
    executed = previous.resource_schedule.iloc[:2].copy()

    result = solve_intraday_rolling(
        load_forecast=np.array([0.1, 0.1]),
        realtime_price_forecast=np.array([700.0, 800.0]),
        current_soc=float(previous.soc.iloc[2]),
        bess=bess,
        config=config,
        previous_plan=previous,
        executed_prefix=executed,
        solver=FailingSolver(),
    )

    pd.testing.assert_frame_equal(result.executed_prefix, executed)
    assert result.fallback_used is True
    assert result.schedule.decision_trace.fallback_used is True
    assert (
        result.schedule.resource_schedule["p_discharge"]
        <= np.array([0.1, 0.1]) / config.market.dt + 1e-9
    ).all()
    assert result.schedule.soc.between(
        bess["socmin"],
        bess["socmax"],
    ).all()


def test_intraday_uses_latest_vintage_and_remaining_single_settlement_inputs():
    """Ignoring the rolling vintage, scenarios or contract inputs would break traceability."""
    from ele_trading.scenario.contracts import Scenario, ScenarioSet
    from ele_trading.markets.single_settlement.config_loader import load_market_config
    from ele_trading.operations.day_ahead_coupled import (
        solve_day_ahead_operational,
    )
    from ele_trading.operations.intraday_rolling import (
        solve_intraday_rolling,
    )

    config = load_market_config(
        PROJECT_ROOT / "configs" / "markets" / "single_settlement.yaml"
    )
    config.scenario.scenario_cvar_weight = 0.1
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
    previous = solve_day_ahead_operational(
        np.full(4, 3.0),
        np.array([100.0, 100.0, 500.0, 500.0]),
        bess,
        config,
    )
    executed = previous.resource_schedule.iloc[:2].copy()
    issue = pd.Timestamp("2026-07-01 12:00", tz="Asia/Shanghai")
    index = pd.date_range(
        "2026-07-01 12:15",
        periods=2,
        freq="15min",
        tz="Asia/Shanghai",
    )
    scenarios = tuple(
        Scenario(
            scenario_id=name,
            probability=0.5,
            issue_time=issue,
            trajectories={
                "price": pd.Series(prices, index=index),
                "load": pd.Series([3.0, 3.0], index=index),
            },
            seed=seed,
            source_versions={"price": "price-v2", "load": "load-v2"},
        )
        for name, prices, seed in (
            ("low", [300.0, 350.0], 3),
            ("high", [700.0, 900.0], 4),
        )
    )
    scenario_set = ScenarioSet(
        horizon=2,
        valid_time_index=index,
        units={"price": "CNY/MWh", "load": "MWh/period"},
        scenarios=scenarios,
    )

    result = solve_intraday_rolling(
        load_forecast=np.array([3.0, 3.0]),
        realtime_price_forecast=np.array([500.0, 600.0]),
        current_soc=float(previous.soc.iloc[2]),
        bess=bess,
        config=config,
        previous_plan=previous,
        executed_prefix=executed,
        input_versions={"price": "price-v2", "load": "load-v2"},
        q_long=np.array([1.0, 1.0]),
        p_long=np.array([300.0, 300.0]),
        p_ref=np.array([500.0, 600.0]),
        scenario_set=scenario_set,
        settlement=SINGLE_SETTLEMENT_MODE.settlement,
    )

    assert result.fallback_used is False
    assert result.schedule.soc.iloc[0] == float(previous.soc.iloc[2])
    assert result.schedule.decision_trace.input_versions["price"] == "price-v2"
    assert (
        result.schedule.decision_trace.objective_components[
            "contract_difference"
        ]
        == -500.0
    )
