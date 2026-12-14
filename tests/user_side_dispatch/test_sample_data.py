"""用户侧储能、光伏及光储组合的配置、时序和求解样例。"""

from pathlib import Path

import pytest

from ele_trading.user_side_dispatch import (
    UserSideBESSDispatchInput,
    UserSideDispatchPolicy,
    UserSidePVBESSDispatchInput,
    UserSidePVDispatchInput,
    build_synthetic_user_side_bess_dispatch_frame,
    build_synthetic_user_side_pv_bess_dispatch_frame,
    build_synthetic_user_side_pv_dispatch_frame,
    build_user_side_bess_dispatch_input,
    build_user_side_pv_bess_dispatch_input,
    build_user_side_pv_dispatch_input,
    run_user_side_bess_dispatch,
    run_user_side_pv_bess_dispatch,
    run_user_side_pv_dispatch,
)
from ele_trading.utils.io import read_yaml

CONFIG_DIR = Path(__file__).resolve().parents[2] / "configs" / "user_side_dispatch"


def _load(kind):
    return read_yaml(CONFIG_DIR / f"user_side_{kind}_dispatch.yaml")


@pytest.mark.parametrize("kind, extras", [
    ("bess", {"bess"}),
    ("pv", {"export"}),
    ("pv_bess", {"bess", "export", "policy"}),
], ids=["bess", "pv", "pv_bess"])
def test_dispatch_config(kind, extras):
    config = _load(kind)
    assert set(config) == {"dispatch", "synthetic_data"} | extras
    assert config["dispatch"]["step_hours"] > 0
    assert config["synthetic_data"]["periods"] > 0
    if "bess" in extras:
        assert config["bess"]["capacity"] > 0


def _check_frame(frame, periods, *, has_pv):
    numeric = ["load_forecast", "pv_forecast", "buy_price"] if has_pv else ["load_forecast", "buy_price"]
    assert len(frame) == periods
    assert list(frame.columns) == ["timestamp", *numeric, "price_type"]
    assert frame[numeric].ge(0).all().all()
    assert frame["timestamp"].is_monotonic_increasing
    assert frame["timestamp"].is_unique


@pytest.mark.parametrize("kind, build", [
    ("bess", build_synthetic_user_side_bess_dispatch_frame),
    ("pv", build_synthetic_user_side_pv_dispatch_frame),
    ("pv_bess", build_synthetic_user_side_pv_bess_dispatch_frame),
], ids=["bess", "pv", "pv_bess"])
def test_dispatch_frame(kind, build):
    config = _load(kind)
    _check_frame(build(config), config["synthetic_data"]["periods"], has_pv=kind != "bess")


@pytest.mark.parametrize("kind, build, input_type, solve", [
    ("bess", build_user_side_bess_dispatch_input, UserSideBESSDispatchInput, run_user_side_bess_dispatch),
    ("pv", build_user_side_pv_dispatch_input, UserSidePVDispatchInput, run_user_side_pv_dispatch),
    ("pv_bess", build_user_side_pv_bess_dispatch_input, UserSidePVBESSDispatchInput, run_user_side_pv_bess_dispatch),
], ids=["bess", "pv", "pv_bess"])
def test_dispatch_solution(kind, build, input_type, solve):
    config = _load(kind)
    dispatch_input = build(config)
    assert isinstance(dispatch_input, input_type)
    if kind == "pv_bess":
        assert isinstance(dispatch_input.policy, UserSideDispatchPolicy)
    result = solve(dispatch_input)
    assert len(result.grid_import) == config["synthetic_data"]["periods"]
    assert result.constraint_violations == {}
    if kind == "bess":
        assert result.total_cost >= 0


def _config():
    return {
        "dispatch": {
            "demand_charge_rate": 20.0,
            "step_hours": 1.0,
            "cycle_cost_rate": 0.01,
            "terminal_soc_target": 4.0,
        },
        "bess": {
            "capacity": 10.0,
            "soc_min": 1.0,
            "soc_max": 10.0,
            "p_ch_max": 4.0,
            "p_dis_max": 4.0,
            "eta_ch": 0.95,
            "eta_dis": 0.95,
            "initial_soc": 4.0,
        },
        "export": {
            "allow_export": True,
            "sell_price": 0.3,
            "export_limit": 5.0,
            "curtailment_cost_rate": 0.0,
        },
        "synthetic_data": {
            "start_time": "2026-01-01 00:00:00",
            "periods": 24,
            "freq_minutes": 60,
            "base_load": 5.0,
            "midday_peak_load": 3.0,
            "evening_peak_load": 6.0,
            "pv_peak_power": 9.0,
            "valley_price": 0.28,
            "flat_price": 0.62,
            "peak_price": 1.05,
            "price_type_periods": [
                {"type": "valley", "start_hour": 0, "end_hour": 7},
                {"type": "flat", "start_hour": 7, "end_hour": 17},
                {"type": "peak", "start_hour": 17, "end_hour": 22},
                {"type": "flat", "start_hour": 22, "end_hour": 24},
            ],
        },
    }


def test_synthetic_pv_frame_shape_and_columns():
    _check_frame(build_synthetic_user_side_pv_dispatch_frame(_config()), 24, has_pv=True)


def test_synthetic_pv_inputs_solve_without_violations():
    config = _config()
    pv_input = build_user_side_pv_dispatch_input(config)
    pv_bess_input = build_user_side_pv_bess_dispatch_input(config)

    pv_result = run_user_side_pv_dispatch(pv_input)
    pv_bess_result = run_user_side_pv_bess_dispatch(pv_bess_input)

    assert isinstance(pv_input, UserSidePVDispatchInput)
    assert isinstance(pv_bess_input, UserSidePVBESSDispatchInput)
    assert pv_result.constraint_violations == {}
    assert pv_bess_result.constraint_violations == {}
