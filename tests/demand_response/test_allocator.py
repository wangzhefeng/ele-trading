"""需求响应分配。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from ele_trading.demand_response.allocator import (
    estimate_arbitrage_opportunity_cost,
    evaluate_dr_participation,
)
from ele_trading.markets.single_settlement.contracts import MarketConfig


@pytest.fixture
def config():
    return MarketConfig()


class TestDRAllocator:
    def test_participate_when_compensation_high(self, config):
        """Should participate when DR compensation > opportunity cost."""
        adjustable = np.full(96, 5.0)  # 5 MW available
        config.dr.dr_compensation_per_mwh = 2000.0
        config.dr.dr_window_start = 40
        config.dr.dr_window_end = 60
        decision = evaluate_dr_participation(
            adjustable,
            config,
            p_net_plan=np.zeros(96),
            realtime_price_forecast=np.full(96, 300.0),
        )
        assert decision.participate
        assert decision.response_qty > 0
        assert decision.expected_compensation > decision.arbitrage_opportunity_cost

    def test_reject_when_compensation_low(self, config):
        """Should reject when DR compensation < opportunity cost."""
        adjustable = np.full(96, 5.0)
        config.dr.dr_compensation_per_mwh = 10.0
        config.dr.dr_window_start = 40
        config.dr.dr_window_end = 60
        p_net_plan = np.zeros(96)
        p_net_plan[40:60] = 3.0
        decision = evaluate_dr_participation(
            adjustable,
            config,
            p_net_plan=p_net_plan,
            realtime_price_forecast=np.full(96, 300.0),
        )
        assert not decision.participate
        assert decision.reject_reason is not None

    def test_opportunity_cost_from_plan(self, config):
        """机会成本由日前计划实算：高价窗口放电计划的套利收益应被计入（§9）。"""
        horizon = 96
        p_real_pre = np.full(horizon, 300.0)
        p_real_pre[40:60] = 800.0  # 响应窗口为高价时段
        p_b_plan = np.zeros(horizon)
        p_b_plan[40:60] = 3.0  # 计划窗口内 3MW 放电套利

        cost = estimate_arbitrage_opportunity_cost(
            p_b_plan,
            p_real_pre,
            (40, 60),
            dt=config.market.dt,
        )
        expected = 3.0 * 800.0 * 0.25 * 20
        assert cost == pytest.approx(expected)

        # 用实算机会成本做决策：补偿低于实算成本时拒绝
        adjustable = np.full(horizon, 3.0)
        config.dr.dr_compensation_per_mwh = 500.0
        config.dr.dr_window_start = 40
        config.dr.dr_window_end = 60
        decision = evaluate_dr_participation(
            adjustable,
            config,
            p_net_plan=p_b_plan,
            realtime_price_forecast=p_real_pre,
        )
        # 补偿 500*15=7500 < 机会成本 12000 → 拒绝
        assert not decision.participate


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_dr_participation_uses_only_market_config_economics():
    """Changing the configured default penalty must change the real decision."""
    import inspect

    from ele_trading.markets.single_settlement.config_loader import load_market_config
    from ele_trading.demand_response.allocator import (
        evaluate_dr_participation,
    )

    config = load_market_config(
        PROJECT_ROOT / "configs" / "markets" / "single_settlement.yaml"
    )
    config.dr.dr_window_start = 0
    config.dr.dr_window_end = 4
    config.dr.dr_compensation_per_mwh = 100.0
    config.dr.dr_penalty_per_mwh = 400.0
    config.dr.dr_minimum_margin = 10.0
    config.dr.dr_minimum_response_mwh = 0.5
    adjustable = np.ones(4)
    p_net_plan = np.zeros(4)
    price = np.full(4, 300.0)

    accepted = evaluate_dr_participation(
        adjustable,
        config,
        p_net_plan=p_net_plan,
        realtime_price_forecast=price,
        expected_shortfall_mwh=0.1,
    )
    config.dr.dr_penalty_per_mwh = 1000.0
    rejected = evaluate_dr_participation(
        adjustable,
        config,
        p_net_plan=p_net_plan,
        realtime_price_forecast=price,
        expected_shortfall_mwh=0.1,
    )

    assert accepted.participate is True
    assert accepted.expected_penalty == 40.0
    assert accepted.net_margin == 60.0
    assert rejected.participate is False
    assert "dr_compensation" not in inspect.signature(
        evaluate_dr_participation
    ).parameters
    assert "margin" not in inspect.signature(
        evaluate_dr_participation
    ).parameters
