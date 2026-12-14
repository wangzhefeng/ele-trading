"""单结算配置与报表。"""

from __future__ import annotations

from pathlib import Path

import numpy as np


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_single_settlement_identity_when_reference_is_real_time_price():
    """Wrong contract-price reference would break the single-settlement identity."""
    from ele_trading.markets.single_settlement.settlement import (
        compute_contract_difference,
        compute_energy_cost,
    )

    q_real = np.array([8.0, 12.0])
    p_real = np.array([320.0, 410.0])
    q_long = np.array([5.0, 7.0])
    p_long = np.array([280.0, 360.0])

    actual = compute_energy_cost(q_real, p_real) + compute_contract_difference(
        q_long,
        p_long,
        p_ref=p_real,
    )
    expected = q_long * p_long + (q_real - q_long) * p_real

    np.testing.assert_allclose(actual, expected)


def test_market_config_is_one_to_one_and_contains_dr_rules():
    """Unknown or removed dual-settlement fields must not re-enter configuration."""
    from dataclasses import fields

    from ele_trading.markets.single_settlement.config_loader import load_market_config
    from ele_trading.markets.single_settlement.contracts import MarketConfig

    config = load_market_config(
        PROJECT_ROOT / "configs" / "markets" / "single_settlement.yaml"
    )
    configured_fields = {field.name for field in fields(MarketConfig)}

    assert config.market.dt == 0.25
    assert config.market.settlement_mode == "single_settlement"
    assert config.market.long_recovery_lower_ratio == 0.90
    assert config.dr.dr_compensation_per_mwh > 0.0
    assert config.dr.dr_penalty_per_mwh > 0.0
    assert config.dr.dr_minimum_margin >= 0.0
    assert configured_fields.isdisjoint(
        {
            "lam_l",
            "lam_u",
            "dayahead_mode",
            "dayahead_price_reporting",
            "w_pen",
        }
    )


def test_settlement_report_items_adjustments_once():
    """Omitting or double-counting any signed adjustment would change the total."""
    from ele_trading.markets.single_settlement.config_loader import load_market_config
    from ele_trading.markets.single_settlement.settlement import (
        build_settlement_report,
        compute_long_recovery,
    )

    config = load_market_config(
        PROJECT_ROOT / "configs" / "markets" / "single_settlement.yaml"
    )
    recovery = compute_long_recovery(
        q_long_month=50.0,
        p_long_month=400.0,
        q_real_month=100.0,
        p_ref_month=300.0,
        config=config,
    )
    report = build_settlement_report(
        q_real=np.array([8.0, 12.0]),
        p_real=np.array([300.0, 400.0]),
        q_long=np.array([5.0, 7.0]),
        p_long=np.array([280.0, 350.0]),
        p_ref=np.array([300.0, 400.0]),
        long_recovery=recovery,
        dr_adjustment=-20.0,
        degradation_cost=12.0,
        execution_adjustment=3.0,
        baseline_cost=10_000.0,
    )

    expected_total = (
        report.energy_cost
        + report.contract_difference
        + report.long_recovery
        + report.dr_adjustment
        + report.degradation_cost
        + report.execution_adjustment
    )
    assert recovery > 0.0
    assert report.total_cost == expected_total
    assert report.delta_cost == report.baseline_cost - report.total_cost
