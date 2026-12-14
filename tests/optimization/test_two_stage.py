"""两阶段模型求解和 CVaR 目标权重。"""

from math import isfinite

import pytest
from pulp import value

from ele_trading.optimization.solver import SolveStatus, solve_pulp_model
from ele_trading.optimization.two_stage_cvar import build_two_stage_cvar_model


def _model(periods, probabilities, day_ahead, real_time, **options):
    times = list(range(periods))
    scenarios = list(range(len(probabilities)))
    return build_two_stage_cvar_model(
        T=times, OMEGA=scenarios, p_omega=dict(enumerate(probabilities)),
        pi_da={t: day_ahead for t in times},
        pi_rt={(t, w): real_time[w] for t in times for w in scenarios},
        soc0=5.0, soc_min=1.0, soc_max=10.0,
        p_ch_max=3.0, p_dis_max=3.0,
        eta_ch=0.95, eta_dis=0.95, deg_cost=0.01,
        kappa_pos=0.25, kappa_neg=0.25, **options,
    )


def test_build_and_solve():
    model = _model(4, [0.2, 0.5, 0.3], 300, [300, 320, 340])
    assert solve_pulp_model(model).status is SolveStatus.OPTIMAL


def test_objective_is_finite():
    model = _model(4, [0.33, 0.34, 0.33], 350, [340, 350, 360])
    assert solve_pulp_model(model).status is SolveStatus.OPTIMAL
    assert isfinite(value(model.objective))


def test_cvar_coefficient_present():
    """尾部超额损失的权重随场景概率变化，不能漏乘风险厌恶系数。"""
    alpha, lam = 0.8, 2.0
    probabilities = [0.25, 0.75]
    model = _model(3, probabilities, 300, [300, 300], alpha=alpha, lam=lam)
    variables = model.variablesDict()
    assert model.objective.get(variables["cvar_var"], 0) == pytest.approx(lam)
    for w, probability in enumerate(probabilities):
        excess = variables[f"cvar_excess_{w}"]
        assert model.objective.get(excess, 0) == pytest.approx(lam * probability / (1 - alpha))
    assert solve_pulp_model(model).status is SolveStatus.OPTIMAL
    assert isfinite(value(model.objective))
