"""日前物理计划与中标约束。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from ele_trading.domain.contracts import AwardedCommitment
from ele_trading.markets.single_settlement.mode import SINGLE_SETTLEMENT_MODE
from ele_trading.operations.day_ahead_coupled import solve_day_ahead_operational


PROJECT_ROOT = Path(__file__).resolve().parents[2]


CONFIG_YAML = PROJECT_ROOT / "configs" / "markets" / "single_settlement.yaml"


BESS = {
    "p_bcmax": 2.0,
    "p_bdmax": 2.0,
    "p_bceff": 0.95,
    "p_bdeff": 0.95,
    "socmin": 1.0,
    "socmax": 5.0,
    "socini": 3.0,
    "cap": 4.0,
}


def _commitment() -> AwardedCommitment:
    index = pd.date_range("2026-07-01 00:15", periods=4, freq="15min", tz="Asia/Shanghai")
    return AwardedCommitment(
        award_id="award-001",
        bid_id="bid-001",
        external_award_reference=None,
        market="test-market",
        product="energy",
        direction="sell",
        required_energy_mwh=pd.Series([0.25, 0.25, 0.0, 0.0], index=index),
        source_version="receipt-v1",
    )


def test_awarded_sell_energy_creates_delivery_floor_in_day_ahead_plan() -> None:
    """低价下本不放电的 BESS 仍须在成交时段交付已售能量。"""
    config = SINGLE_SETTLEMENT_MODE.load_config(CONFIG_YAML)
    config.dr.dr_enabled = False
    load = np.full(4, 0.75)
    price = np.full(4, 10.0)

    plan = solve_day_ahead_operational(
        load,
        price,
        BESS,
        config,
        awarded_commitment=_commitment(),
    )

    delivered = plan.resource_schedule["p_discharge"].iloc[:2].sum() * config.market.dt
    assert delivered >= 0.5 - 1e-9


def test_day_ahead_plan_is_physical_and_ignores_explanatory_price_signal():
    """Using an explanatory day-ahead price as a financial input would alter this plan."""
    from ele_trading.markets.single_settlement.config_loader import load_market_config
    from ele_trading.operations.day_ahead_coupled import (
        solve_day_ahead_operational,
    )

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
    load = np.full(4, 3.0)
    realtime_price = np.array([100.0, 100.0, 500.0, 500.0])

    low_signal = solve_day_ahead_operational(
        load,
        realtime_price,
        bess,
        config,
        explanatory_price_signal=np.zeros(4),
    )
    high_signal = solve_day_ahead_operational(
        load,
        realtime_price,
        bess,
        config,
        explanatory_price_signal=np.full(4, 10_000.0),
    )

    assert low_signal.resource_schedule["p_charge"].sum() > 0.0
    assert low_signal.resource_schedule["p_discharge"].sum() > 0.0
    assert low_signal.soc.between(bess["socmin"], bess["socmax"]).all()
    pd.testing.assert_frame_equal(
        low_signal.resource_schedule,
        high_signal.resource_schedule,
    )
    assert low_signal.expected_cost == high_signal.expected_cost


def test_day_ahead_objective_itemizes_contract_dr_and_scenario_cvar():
    """Dropping a cost component or the scenario tail risk would break the trace."""
    from ele_trading.scenario.contracts import Scenario, ScenarioSet
    from ele_trading.markets.single_settlement.config_loader import load_market_config
    from ele_trading.operations.day_ahead_coupled import (
        solve_day_ahead_operational,
    )

    config = load_market_config(
        PROJECT_ROOT / "configs" / "markets" / "single_settlement.yaml"
    )
    config.scenario.scenario_cvar_weight = 0.25
    bess = {
        "p_bcmax": 1.0,
        "p_bdmax": 1.0,
        "p_bceff": 0.95,
        "p_bdeff": 0.95,
        "socmin": 1.0,
        "socmax": 4.0,
        "socini": 2.0,
        "cap": 3.0,
    }
    issue = pd.Timestamp("2026-07-01 00:00", tz="Asia/Shanghai")
    index = pd.date_range(
        "2026-07-01 00:15",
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
                "load": pd.Series([2.0, 2.0], index=index),
            },
            seed=seed,
            source_versions={"price": "price-v1", "load": "load-v1"},
        )
        for name, prices, seed in (
            ("low", [100.0, 120.0], 1),
            ("high", [400.0, 800.0], 2),
        )
    )
    scenario_set = ScenarioSet(
        horizon=2,
        valid_time_index=index,
        units={"price": "CNY/MWh", "load": "MWh/period"},
        scenarios=scenarios,
    )

    plan = solve_day_ahead_operational(
        np.array([2.0, 2.0]),
        np.array([250.0, 450.0]),
        bess,
        config,
        q_long=np.array([1.0, 1.0]),
        p_long=np.array([300.0, 300.0]),
        p_ref=np.array([250.0, 450.0]),
        scenario_set=scenario_set,
        settlement=SINGLE_SETTLEMENT_MODE.settlement,
    )

    components = plan.decision_trace.objective_components
    assert components["contract_difference"] == -100.0
    assert plan.expected_risk > 0.0


def test_day_ahead_scenario_cost_uses_load_minus_wind_and_pv():
    """Joint scenarios must price net load, not gross demand alone."""
    from ele_trading.scenario.contracts import Scenario, ScenarioSet
    from ele_trading.markets.single_settlement.config_loader import load_market_config
    from ele_trading.operations.day_ahead_coupled import (
        solve_day_ahead_operational,
    )

    config = load_market_config(
        PROJECT_ROOT / "configs" / "markets" / "single_settlement.yaml"
    )
    config.scenario.scenario_cvar_weight = 0.0
    bess = {
        "p_bcmax": 0.0,
        "p_bdmax": 0.0,
        "p_bceff": 0.95,
        "p_bdeff": 0.95,
        "socmin": 1.0,
        "socmax": 2.0,
        "socini": 1.0,
        "cap": 1.0,
    }
    issue = pd.Timestamp("2026-07-01 00:00", tz="Asia/Shanghai")
    index = pd.date_range(
        "2026-07-01 00:15",
        periods=2,
        freq="15min",
        tz="Asia/Shanghai",
    )
    scenario_set = ScenarioSet(
        horizon=2,
        valid_time_index=index,
        units={
            "price": "CNY/MWh",
            "load": "MWh/period",
            "wind_power": "MWh/period",
            "pv_power": "MWh/period",
        },
        scenarios=(
            Scenario(
                scenario_id="renewable",
                probability=1.0,
                issue_time=issue,
                trajectories={
                    "price": pd.Series([100.0, 100.0], index=index),
                    "load": pd.Series([2.0, 2.0], index=index),
                    "wind_power": pd.Series([1.0, 1.0], index=index),
                    "pv_power": pd.Series([0.5, 0.5], index=index),
                },
                seed=1,
                source_versions={
                    "price": "price-v1",
                    "load": "load-v1",
                    "wind_power": "wind-v1",
                    "pv_power": "pv-v1",
                },
            ),
        ),
    )

    plan = solve_day_ahead_operational(
        np.array([2.0, 2.0]),
        np.array([100.0, 100.0]),
        bess,
        config,
        scenario_set=scenario_set,
    )

    assert plan.decision_trace.objective_components["energy_cost"] == 100.0
