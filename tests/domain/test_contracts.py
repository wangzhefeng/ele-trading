"""领域契约、持仓类型与公共导出。"""

from __future__ import annotations

import pandas as pd
import pytest

from ele_trading.domain import (
    contracts,
    ContractType,
    PositionState,
    AwardFulfillment,
    AwardedCommitment,
    MatchedAward,
    ResourceExecutionDeviation,
    ResourceMetering,
    match_award_receipt,
)


AS_OF = pd.Timestamp("2026-07-01 00:00", tz="Asia/Shanghai")


INDEX = pd.date_range(AS_OF + pd.Timedelta(minutes=15), periods=2, freq="15min")


def _position(**overrides) -> PositionState:
    values = {
        "as_of": AS_OF,
        "q_long": pd.Series(1.0, index=INDEX),
        "p_long": pd.Series(300.0, index=INDEX),
        "source_version": "position-v1",
    }
    values.update(overrides)
    return PositionState(**values)


def test_legacy_position_state_defaults_to_explicit_financial_difference():
    position = _position()

    assert position.contract_type is ContractType.FINANCIAL_DIFFERENCE


def test_position_state_rejects_string_contract_type_to_avoid_implicit_semantics():
    with pytest.raises(ValueError, match="contract_type"):
        _position(contract_type="physical_delivery")


def test_award_commitment_contracts_are_exported_from_domain() -> None:
    """上层消费者只通过领域包导入公开契约。"""
    assert AwardedCommitment is contracts.AwardedCommitment
    assert AwardFulfillment is contracts.AwardFulfillment
    assert MatchedAward is contracts.MatchedAward
    assert ResourceMetering is contracts.ResourceMetering
    assert ResourceExecutionDeviation is contracts.ResourceExecutionDeviation
    assert match_award_receipt is contracts.match_award_receipt


def test_active_contracts_describe_operations_and_itemized_settlement():
    """Reintroducing bid quantities or a bundled settlement total would break v2."""
    from dataclasses import fields

    from ele_trading.domain.contracts import (
        DecisionTrace,
        OperationalPlan,
    )
    from ele_trading.markets.single_settlement.contracts import SettlementReport

    trace = DecisionTrace(
        decision_time=pd.Timestamp("2026-07-01", tz="Asia/Shanghai"),
        input_versions={"load": "load-v1"},
        model_versions={"dispatch": "dispatch-v2"},
        config_version="sha256:test",
        solver_name="cbc",
        solver_version="2.10",
        solver_status="optimal",
        objective_components={"energy_cost": 120.0},
        active_constraints={"terminal_soc": (3,)},
    )
    schedule = pd.DataFrame(
        {
            "p_charge": [1.0, 0.0],
            "p_discharge": [0.0, 1.0],
            "p_net": [-1.0, 1.0],
        }
    )
    plan = OperationalPlan(
        resource_schedule=schedule,
        soc=pd.Series([5.0, 5.2, 4.9]),
        expected_cost=120.0,
        expected_risk=8.0,
        constraint_trace={"terminal_soc": (1,)},
        decision_trace=trace,
    )
    report = SettlementReport(
        energy_cost=100.0,
        contract_difference=-10.0,
        long_recovery=5.0,
        dr_adjustment=-3.0,
        degradation_cost=2.0,
        execution_adjustment=1.0,
        total_cost=95.0,
        baseline_cost=110.0,
        delta_cost=15.0,
        trace=trace,
    )

    assert list(plan.resource_schedule) == [
        "p_charge",
        "p_discharge",
        "p_net",
    ]
    assert report.total_cost == 95.0
    operational_fields = {field.name for field in fields(OperationalPlan)}
    assert operational_fields.isdisjoint(
        {"q_dayah", "bid_prices", "expected_revenue"}
    )


def test_active_package_exports_only_v2_trading_contracts():
    """Leaving new contracts unexported would keep callers on removed v1 names."""
    import ele_trading.domain as domain
    import ele_trading.markets.single_settlement as single_settlement
    import ele_trading.trading as trading

    for name in (
        "DecisionTrace",
        "PositionState",
        "MarketForecastBundle",
        "OperationalPlan",
        "IntradayPlan",
    ):
        assert hasattr(domain, name)
    assert hasattr(single_settlement, "SettlementReport")
    assert not hasattr(trading, "DayAheadPlan")
