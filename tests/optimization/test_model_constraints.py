"""储能核、风险约束与求解器边界。"""

from __future__ import annotations

import pytest


def test_bess_kernel_enforces_efficiency_terminal_throughput_and_no_export():
    """Removing any shared physical constraint changes this hand-solved path."""
    from pulp import LpMaximize, LpProblem, lpSum, value

    from ele_trading.optimization.bess_model import (
        BESSConfig,
        add_bess_constraints,
    )
    from ele_trading.optimization.solver import (
        SolveStatus,
        solve_pulp_model,
    )

    model = LpProblem("bess-physical-contract", LpMaximize)
    bess = add_bess_constraints(
        model,
        (0, 1),
        BESSConfig(
            soc0=1.0,
            soc_min=0.0,
            soc_max=2.0,
            p_ch_max=1.0,
            p_dis_max=1.0,
            eta_ch=0.5,
            eta_dis=0.5,
            dt=1.0,
            terminal_soc=0.5,
            max_throughput=1.5,
            no_export=True,
        ),
        net_load={0: 0.0, 1: 0.5},
        prefix="physical",
    )
    model += bess.p_charge[0] == 1.0
    model += lpSum(bess.p_discharge.values())

    solved = solve_pulp_model(model)

    assert solved.status is SolveStatus.OPTIMAL
    assert value(bess.p_discharge[1]) == pytest.approx(0.5)
    assert value(bess.soc[0]) == pytest.approx(1.5)
    assert value(bess.soc[1]) == pytest.approx(0.5)
    assert sum(
        value(bess.p_charge[t]) + value(bess.p_discharge[t])
        for t in (0, 1)
    ) == pytest.approx(1.5)
    assert all(
        value(bess.p_discharge[t]) - value(bess.p_charge[t])
        <= {0: 0.0, 1: 0.5}[t] + 1e-8
        for t in (0, 1)
    )


def test_cvar_auxiliary_matches_hand_computed_weighted_tail():
    """Wrong alpha scaling or probability weights must miss CVaR=5."""
    from pulp import LpMinimize, LpProblem, value

    from ele_trading.optimization.risk import (
        add_cvar_auxiliaries,
        weighted_var_cvar,
    )
    from ele_trading.optimization.solver import (
        SolveStatus,
        solve_pulp_model,
    )

    model = LpProblem("hand-cvar", LpMinimize)
    cvar = add_cvar_auxiliaries(
        model,
        losses={"base": 0.0, "stress": 10.0},
        probabilities={"base": 0.75, "stress": 0.25},
        alpha=0.5,
    )
    model += cvar.expression

    solved = solve_pulp_model(model)

    assert solved.status is SolveStatus.OPTIMAL
    assert value(cvar.var) == pytest.approx(0.0)
    assert value(cvar.expression) == pytest.approx(5.0)
    assert weighted_var_cvar(
        {"base": 0.0, "stress": 10.0},
        {"base": 0.75, "stress": 0.25},
        alpha=0.5,
    ) == pytest.approx((0.0, 5.0))


def test_solver_boundary_reports_infeasible_without_objective():
    """Treating an infeasible model as solved must fail this typed boundary."""
    from pulp import LpMinimize, LpProblem, LpVariable

    from ele_trading.optimization.solver import (
        SolveStatus,
        solve_pulp_model,
    )

    model = LpProblem("infeasible-boundary", LpMinimize)
    decision = LpVariable("decision")
    model += decision
    model += decision >= 1.0
    model += decision <= 0.0

    result = solve_pulp_model(model)

    assert result.status is SolveStatus.INFEASIBLE
    assert result.objective_value is None
