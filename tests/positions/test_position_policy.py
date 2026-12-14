"""中长期持仓与缺口策略。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_mid_long_plan_has_no_financial_day_ahead_position():
    """Splitting uncovered energy into a day-ahead position would violate v2."""
    from ele_trading.markets.single_settlement.config_loader import load_market_config
    from ele_trading.positions.mid_long_planner import plan_mid_long_position

    config = load_market_config(
        PROJECT_ROOT / "configs" / "markets" / "single_settlement.yaml"
    )
    months = pd.period_range("2026-08", periods=3, freq="M")
    load = pd.Series([100.0, 120.0, 110.0], index=months)
    p_long = pd.Series([280.0, 290.0, 300.0], index=months)
    p_real = pd.Series([350.0, 360.0, 370.0], index=months)

    plan = plan_mid_long_position(
        load,
        p_long,
        p_real,
        budget=200_000.0,
        config=config,
    )

    assert not hasattr(plan, "alpha_dayah")
    assert plan.alpha_long + plan.alpha_real == 1.0
    assert plan.coverage == plan.alpha_long
    expected = float(
        np.sum(plan.q_long_monthly * p_long)
        + np.sum((load - plan.q_long_monthly) * p_real)
    )
    assert plan.expected_cost == expected


def test_monthly_gap_without_orderbook_returns_transparent_corridor():
    """Returning a synthetic order instead of a corridor would hide missing data."""
    from ele_trading.markets.single_settlement.config_loader import load_market_config
    from ele_trading.positions.monthly_trader import build_position_corridor

    config = load_market_config(
        PROJECT_ROOT / "configs" / "markets" / "single_settlement.yaml"
    )
    corridor = build_position_corridor(
        position_gap=-10.0,
        tolerance=2.0,
        price_band=(280.0, 320.0),
        config=config,
    )

    assert corridor.direction == "buy"
    assert corridor.qty_range == (8.0, 12.0)
    assert corridor.price_range == (280.0, 320.0)
    assert "orderbook" in corridor.reason
