from __future__ import annotations

from datetime import datetime

import pytest

import ele_trading.user_side_dispatch as optimization
from ele_trading.user_side_dispatch.interfaces import (
    DistributedBESSDemandChargeConfig,
    DistributedBESSDispatchInput,
    DistributedBESSDispatchPolicy,
    DistributedBESSNodeParams,
)


def _timestamps() -> list[datetime]:
    return [
        datetime(2024, 1, 1, 0, 0),
        datetime(2024, 1, 1, 0, 15),
        datetime(2024, 1, 1, 0, 30),
        datetime(2024, 1, 1, 0, 45),
    ]


def _nodes() -> list[DistributedBESSNodeParams]:
    return [
        DistributedBESSNodeParams(
            name="n1",
            transformer_capacity_kw=100.0,
            bess_power_kw=50.0,
            bess_capacity_kwh=100.0,
            soc_min_kwh=0.0,
            soc_max_kwh=100.0,
            charge_efficiency=0.95,
            discharge_efficiency=0.95,
        ),
        DistributedBESSNodeParams(
            name="n2",
            transformer_capacity_kw=100.0,
            bess_power_kw=50.0,
            bess_capacity_kwh=100.0,
            soc_min_kwh=0.0,
            soc_max_kwh=100.0,
            charge_efficiency=0.95,
            discharge_efficiency=0.95,
        ),
    ]


def _dispatch_input() -> DistributedBESSDispatchInput:
    return DistributedBESSDispatchInput(
        timestamps=_timestamps(),
        local_load_forecast=[
            [40.0, 40.0, 40.0, 40.0],
            [20.0, 20.0, 20.0, 20.0],
        ],
        system_load_forecast=[60.0, 60.0, 60.0, 60.0],
        buy_price=[0.2, 0.2, 0.8, 0.8],
        price_type=["谷", "谷", "峰", "峰"],
        nodes=_nodes(),
        initial_soc_kwh=[20.0, 20.0],
        step_hours=0.25,
        demand_charge_rate=10.0,
        grid_import_formula="park_baseline",
        grid_import_nonneg=True,
        demand_charge=DistributedBESSDemandChargeConfig(mode="point_max"),
        policy=DistributedBESSDispatchPolicy(
            charge_allowed_hours=[0],
            discharge_allowed_hours=[0],
        ),
    )


def test_package_exports_distributed_bess_dispatch_api():
    assert optimization.DistributedBESSNodeParams is DistributedBESSNodeParams
    assert optimization.DistributedBESSDispatchInput is DistributedBESSDispatchInput
    assert optimization.run_distributed_bess_dispatch is not None


def test_run_distributed_bess_dispatch_returns_expected_result_fields():
    result = optimization.run_distributed_bess_dispatch(_dispatch_input())

    assert len(result.charge_power_by_node) == 2
    assert len(result.discharge_power_by_node) == 2
    assert len(result.soc_by_node) == 2
    assert len(result.grid_import_total) == 4
    assert result.demand_cost >= 0.0
    assert result.total_cost == pytest.approx(
        result.energy_cost
        + result.demand_cost
        + result.cross_flow_cost
        + result.smooth_cost
        + result.soc_target_cost
    )


def test_run_distributed_bess_dispatch_supports_sliding_window_demand_charge():
    node = DistributedBESSNodeParams(
        name="n1",
        transformer_capacity_kw=100.0,
        bess_power_kw=0.0,
        bess_capacity_kwh=100.0,
        soc_min_kwh=0.0,
        soc_max_kwh=100.0,
    )
    point_result = optimization.run_distributed_bess_dispatch(
        DistributedBESSDispatchInput(
            timestamps=_timestamps(),
            local_load_forecast=[[0.0, 10.0, 0.0, 10.0]],
            system_load_forecast=[0.0, 10.0, 0.0, 10.0],
            buy_price=[1.0, 1.0, 1.0, 1.0],
            price_type=["平"] * 4,
            nodes=[node],
            initial_soc_kwh=[0.0],
            step_hours=0.25,
            demand_charge_rate=1.0,
            demand_charge=DistributedBESSDemandChargeConfig(mode="point_max"),
        )
    )
    window_result = optimization.run_distributed_bess_dispatch(
        DistributedBESSDispatchInput(
            timestamps=_timestamps(),
            local_load_forecast=[[0.0, 10.0, 0.0, 10.0]],
            system_load_forecast=[0.0, 10.0, 0.0, 10.0],
            buy_price=[1.0, 1.0, 1.0, 1.0],
            price_type=["平"] * 4,
            nodes=[node],
            initial_soc_kwh=[0.0],
            step_hours=0.25,
            demand_charge_rate=1.0,
            demand_charge=DistributedBESSDemandChargeConfig(
                mode="sliding_window",
                window_minutes=30,
            ),
        )
    )

    assert point_result.max_demand_kw == pytest.approx(10.0)
    assert window_result.max_demand_kw == pytest.approx(5.0)
