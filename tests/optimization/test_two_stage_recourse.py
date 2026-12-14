"""两阶段追索决策与失败边界。"""

from __future__ import annotations

import pandas as pd
import pytest

from tests.scenario.helpers import ISSUE_TIME, VALID_TIMES, _scenario, _scenario_set


def _optimization_scenario_set():
    from ele_trading.scenario.contracts import Scenario, ScenarioSet

    scenarios = tuple(
        Scenario(
            scenario_id=scenario_id,
            probability=0.5,
            issue_time=ISSUE_TIME,
            trajectories={
                "price": pd.Series([50.0], index=VALID_TIMES[:1]),
                "load": pd.Series([1.0], index=VALID_TIMES[:1]),
                "wind_power": pd.Series([0.0], index=VALID_TIMES[:1]),
                "pv_power": pd.Series([0.0], index=VALID_TIMES[:1]),
            },
            seed=23,
            source_versions={
                "price": "price-v1",
                "load": "load-v1",
                "wind_power": "wind-v1",
                "pv_power": "pv-v1",
            },
        )
        for scenario_id in ("base", "stress")
    )
    return ScenarioSet(
        horizon=1,
        valid_time_index=VALID_TIMES[:1],
        units={
            "price": "CNY/MWh",
            "load": "MW",
            "wind_power": "MW",
            "pv_power": "MW",
        },
        scenarios=scenarios,
    )


def test_two_stage_reports_typed_error_for_mutated_scenario_versions():
    """An invalid post-construction ScenarioSet must not escape as an exception."""
    from ele_trading.optimization.bess_model import BESSConfig
    from ele_trading.optimization.solver import SolveStatus
    from ele_trading.optimization.two_stage_cvar import solve_two_stage_cvar

    scenario_set = _optimization_scenario_set()
    scenario_set.scenarios[1].source_versions["price"] = "price-v2"

    result = solve_two_stage_cvar(
        scenario_set,
        bess_config=BESSConfig(
            soc0=0.0,
            soc_min=0.0,
            soc_max=1.0,
            p_ch_max=1.0,
            p_dis_max=1.0,
            eta_ch=1.0,
            eta_dis=1.0,
        ),
        deviation_penalty_positive=0.25,
        deviation_penalty_negative=0.25,
    )

    assert result.solve_status is SolveStatus.ERROR
    assert result.first_stage_bid is None
    assert result.scenario_recourse == {}
    assert "source_versions" in result.solver_result.message


def test_two_stage_requires_explicit_deviation_penalties():
    """Optimization must not invent market penalty coefficients."""
    from ele_trading.optimization.bess_model import BESSConfig
    from ele_trading.optimization.two_stage_cvar import solve_two_stage_cvar

    with pytest.raises(TypeError, match="deviation_penalty"):
        solve_two_stage_cvar(
            _optimization_scenario_set(),
            bess_config=BESSConfig(
                soc0=0.0,
                soc_min=0.0,
                soc_max=1.0,
                p_ch_max=1.0,
                p_dis_max=1.0,
                eta_ch=1.0,
                eta_dis=1.0,
            ),
        )


def test_compat_builder_requires_explicit_deviation_penalties():
    """The legacy builder must not retain hidden penalty defaults."""
    from ele_trading.optimization.two_stage_cvar import (
        build_two_stage_cvar_model,
    )

    with pytest.raises(TypeError, match="kappa"):
        build_two_stage_cvar_model(
            T=[0],
            OMEGA=["base"],
            p_omega={"base": 1.0},
            pi_da={0: 50.0},
            pi_rt={(0, "base"): 50.0},
            soc0=0.0,
            soc_min=0.0,
            soc_max=1.0,
            p_ch_max=1.0,
            p_dis_max=1.0,
            eta_ch=1.0,
            eta_dis=1.0,
            deg_cost=0.0,
        )


def test_two_stage_optimizer_returns_typed_physical_recourse_and_cvar():
    """A model-only skeleton or untyped dict cannot satisfy this solve contract."""
    from ele_trading.optimization.bess_model import BESSConfig
    from ele_trading.optimization.solver import SolveStatus
    from ele_trading.optimization.two_stage_cvar import (
        TwoStageCVaRResult,
        solve_two_stage_cvar,
    )

    scenario_set = _scenario_set(
        [
            _scenario(
                "low",
                0.5,
                {
                    "price": [10.0, 100.0],
                    "load": [0.0, 0.0],
                    "wind_power": [0.0, 0.0],
                    "pv_power": [0.0, 0.0],
                },
            ),
            _scenario(
                "high",
                0.5,
                {
                    "price": [20.0, 120.0],
                    "load": [0.0, 0.0],
                    "wind_power": [0.0, 0.0],
                    "pv_power": [0.0, 0.0],
                },
            ),
        ]
    )
    result = solve_two_stage_cvar(
        scenario_set,
        bess_config=BESSConfig(
            soc0=0.0,
            soc_min=0.0,
            soc_max=1.0,
            p_ch_max=1.0,
            p_dis_max=1.0,
            eta_ch=1.0,
            eta_dis=1.0,
            dt=0.25,
            terminal_soc=0.0,
        ),
        alpha=0.5,
        risk_weight=0.2,
        degradation_cost=0.0,
        deviation_penalty_positive=0.25,
        deviation_penalty_negative=0.25,
    )

    assert isinstance(result, TwoStageCVaRResult)
    assert result.solve_status is SolveStatus.OPTIMAL
    assert result.first_stage_bid is not None
    assert len(result.first_stage_bid) == 2
    assert set(result.scenario_recourse) == {"low", "high"}
    assert result.expected_cost == pytest.approx(
        sum(
            recourse.probability * recourse.cost
            for recourse in result.scenario_recourse.values()
        )
    )
    assert result.var is not None
    assert result.cvar is not None
    assert result.cvar >= result.var - 1e-8
    assert result.trace_metadata["scenario_source_versions"] == (
        scenario_set.source_versions
    )
    for recourse in result.scenario_recourse.values():
        assert recourse.soc[-1] == pytest.approx(0.0)
        assert all(
            charge * discharge == pytest.approx(0.0, abs=1e-8)
            for charge, discharge in zip(
                recourse.p_charge,
                recourse.p_discharge,
            )
        )


def test_two_stage_optimizer_returns_failure_without_zero_schedule():
    """An infeasible no-export case must not return a fake zero schedule."""
    from ele_trading.optimization.bess_model import BESSConfig
    from ele_trading.optimization.solver import SolveStatus
    from ele_trading.optimization.two_stage_cvar import solve_two_stage_cvar

    scenario_set = _scenario_set(
        [
            _scenario(
                "surplus",
                1.0,
                {
                    "price": [50.0],
                    "load": [0.0],
                    "wind_power": [2.0],
                    "pv_power": [0.0],
                },
            )
        ]
    )
    result = solve_two_stage_cvar(
        scenario_set,
        bess_config=BESSConfig(
            soc0=0.0,
            soc_min=0.0,
            soc_max=1.0,
            p_ch_max=1.0,
            p_dis_max=1.0,
            eta_ch=1.0,
            eta_dis=1.0,
            dt=0.25,
            no_export=True,
        ),
        deviation_penalty_positive=0.25,
        deviation_penalty_negative=0.25,
    )

    assert result.solve_status is SolveStatus.INFEASIBLE
    assert result.first_stage_bid is None
    assert result.scenario_recourse == {}
    assert result.expected_cost is None
