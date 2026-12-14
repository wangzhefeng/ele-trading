"""真实 CLI 的业务输出与配置装配。"""

import subprocess
import sys
from pathlib import Path

import pytest

from ele_trading.markets.single_settlement.config_loader import load_market_config

PROJECT_ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    ("script", "expected"),
    [
        ("optimization/run_bess_arbitrage.py", ("objective=", "soc=")),
        ("optimization/run_mpc_demo.py", ("累计窗口目标值=", "soc_next")),
        ("optimization/run_two_stage_skeleton.py", ("目标函数值:",)),
        ("trading/run_pipeline.py", ("single-settlement pipeline", "total=", "delta=")),
        ("trading/run_mid_long.py", ("α_long",)),
        ("trading/run_monthly.py", ("集中竞价阶梯申报", "量价走廊")),
        ("trading/run_dr.py", ("参与",)),
        ("trading/run_day_ahead.py", ("day-ahead operational plan",)),
        ("trading/run_intraday.py", ("intraday rolling plan",)),
        ("user_side_dispatch/run_user_side_bess_dispatch.py", ("total_cost=", "constraint_violations={}")),
        ("user_side_dispatch/run_user_side_pv_dispatch.py", ("total_cost=", "constraint_violations={}")),
        ("user_side_dispatch/run_user_side_pv_bess_dispatch.py", ("total_cost=", "constraint_violations={}")),
        ("user_side_dispatch/run_cvxp_bess_dispatch.py", ("objective_value=",)),
    ],
    ids=lambda arg: Path(arg).stem if isinstance(arg, str) else "output",
)
def test_run_script(demo_root, script, expected):
    args = []
    if Path(script).stem in {"run_pipeline", "run_day_ahead", "run_intraday"}:
        args = ["--scenario-count", "2"]
    output = _run_script(demo_root, script, args)
    for field in expected:
        assert field in output


def _run_script(root, script, args, timeout=120):
    result = subprocess.run(
        [sys.executable, str(root / "app" / script), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=root,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout + result.stderr


def test_run_backtest(demo_root, tmp_path):
    out_dir = tmp_path / "bt"
    output = _run_script(
        demo_root,
        "trading/run_backtest.py",
        ["--days", "2", "--scenario-count", "2", "--out-dir", str(out_dir)],
        timeout=180,
    )
    assert "walk-forward backtest" in output
    assert (out_dir / "backtest_report.csv").is_file()
    assert (out_dir / "manifest.json").is_file()


def test_two_stage_skeleton_uses_market_config_deviation_costs(tmp_path):
    """修改 market YAML 后，two-stage 模型偏差成本系数应随之改变。"""
    from app.optimization.run_two_stage_skeleton import build_demo_model

    source = PROJECT_ROOT / "configs" / "markets" / "single_settlement.yaml"
    models = []
    for name, positive_cost, negative_cost in (
        ("lower", 2.0, 3.0),
        ("higher", 5.0, 7.0),
    ):
        configured = source.read_text()
        configured = configured.replace(
            "  two_stage_scenario_deviation_cost_positive: 0.25",
            f"  two_stage_scenario_deviation_cost_positive: {positive_cost}",
        )
        configured = configured.replace(
            "  two_stage_scenario_deviation_cost_negative: 0.25",
            f"  two_stage_scenario_deviation_cost_negative: {negative_cost}",
        )
        path = tmp_path / f"{name}.yaml"
        path.write_text(configured)
        models.append(build_demo_model(load_market_config(path)))

    coefficients = []
    for model in models:
        variables = {item.name: item for item in model.variables()}
        coefficients.append(
            (
                model.objective.get(variables["deviation_positive_0_0"]),
                model.objective.get(variables["deviation_negative_0_0"]),
            )
        )

    assert coefficients[0] == pytest.approx((0.4, 0.6))
    assert coefficients[1] == pytest.approx((1.0, 1.4))
