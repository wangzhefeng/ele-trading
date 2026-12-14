"""可选依赖和用户侧独立领域边界。"""

from __future__ import annotations

from fnmatch import fnmatch
from importlib.util import find_spec
import subprocess
import sys
import tomllib
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]

CORE_PACKAGES = (
    "data_provider",
    "forecasting",
    "optimization",
    "scenario",
    "utils",
)


def _import_without(blocked_prefix: str, module_names: list[str]) -> None:
    guard = """
import builtins
import importlib
from importlib.util import resolve_name
import sys

blocked = sys.argv[1]
original_import = builtins.__import__

def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    package = globals.get("__package__") if globals else None
    resolved = resolve_name("." * level + name, package) if level and package else name
    if resolved == blocked or resolved.startswith(blocked + "."):
        raise ImportError(f"blocked import: {resolved}")
    return original_import(name, globals, locals, fromlist, level)

builtins.__import__ = guarded_import
for module_name in sys.argv[2:]:
    importlib.import_module(module_name)
"""
    result = subprocess.run(
        [sys.executable, "-c", guard, blocked_prefix, *module_names],
        cwd=PROJECT_ROOT,
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr


def test_active_packages_do_not_load_archived_or_cvxpy_modules():
    """active 包入口不可依赖 todo，且不能触发可选 CVXPY 导入。"""
    probe = """
import importlib
import sys

for module_name in sys.argv[1:]:
    importlib.import_module(module_name)
assert not any(
    name == "cvxpy" or name.startswith("cvxpy.") or ".todo" in name
    for name in sys.modules
), sorted(name for name in sys.modules if name == "cvxpy" or name.startswith("cvxpy.") or ".todo" in name)
"""
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            probe,
            "ele_trading",
            *(f"ele_trading.{package}" for package in CORE_PACKAGES),
        ],
        cwd=PROJECT_ROOT,
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr


def test_user_side_non_cvxpy_imports_do_not_require_cvxpy():
    """用户侧包及其非 CVXPY 模块应在未安装 CVXPY 时仍可导入。"""
    _import_without(
        "cvxpy",
        [
            "ele_trading.user_side_dispatch",
            "ele_trading.user_side_dispatch.user_side_bess_sample",
            "ele_trading.user_side_dispatch.adapters.dispatch_adapters",
            "ele_trading.user_side_dispatch.algorithms.user_side_bess_dispatch_pulp",
        ],
    )


def test_cvxpy_is_a_user_side_optional_dependency():
    """CVXPY 不属于主依赖，只由用户侧 optional extra 声明。"""
    pyproject = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dependencies = pyproject["project"]["dependencies"]
    optional_dependencies = pyproject["project"]["optional-dependencies"]

    assert not any(dependency.startswith("cvxpy") for dependency in dependencies)
    assert any(dep.startswith("cvxpy") for dep in optional_dependencies["archived-user-side"])


def test_user_side_modules_have_one_owner():
    """样例、适配和求解模块只归用户侧领域，不在其他包保留兼容副本。"""
    from ele_trading import user_side_dispatch

    root = Path(user_side_dispatch.__file__).parent
    for path in root.rglob("*.py"):
        if path.name == "__init__.py":
            continue
        for package in ("data_provider", "optimization"):
            assert find_spec(f"ele_trading.{package}.{path.stem}") is None, path
    for package in ("data_provider", "optimization"):
        assert find_spec(f"ele_trading.{package}.todo") is None


def test_optimization_and_user_side_contracts_have_distinct_owners():
    from ele_trading.optimization import contracts
    from ele_trading.user_side_dispatch import interfaces

    assert contracts.BESSArbitrageResult.__module__ == contracts.__name__
    assert contracts.MPCStepResult.__module__ == contracts.__name__
    for contract in (interfaces.UserSideBESSParams, interfaces.CvxpBESSDispatchInput):
        assert contract.__module__ == interfaces.__name__
        assert not hasattr(contracts, contract.__name__)
    assert find_spec("ele_trading.optimization.interfaces") is None


def test_active_package_has_no_user_side_or_todo_exports():
    """active optimization API 不提供用户侧、分布式或 todo 兼容出口。"""
    probe = """
import importlib

optimization = importlib.import_module("ele_trading.optimization")
data_provider = importlib.import_module("ele_trading.data_provider")
for package, names in {
    optimization: (
        "run_user_side_bess_dispatch",
        "run_user_side_renewable_bess_dispatch",
        "run_user_side_renewable_bess_distributed_dispatch",
        "run_cvxp_bess_dispatch",
    ),
    data_provider: (
        "build_user_side_bess_dispatch_input",
        "build_cvxp_bess_dispatch_input",
    ),
}.items():
    for name in names:
        try:
            getattr(package, name)
        except AttributeError:
            continue
        raise AssertionError(f"unexpected active export: {package.__name__}.{name}")
"""
    result = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=PROJECT_ROOT,
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr


def test_user_side_dispatch_is_active_independent_domain(pytestconfig):
    """允许排除无关目录，但不能排除用户侧领域。"""
    folder = PROJECT_ROOT / "tests" / "user_side_dispatch"
    assert folder.is_dir()
    for pattern in pytestconfig.getini("norecursedirs"):
        assert not fnmatch(folder.name, pattern)
        assert not fnmatch(str(folder.relative_to(PROJECT_ROOT)), pattern)


def test_active_scenario_optimization_imports_do_not_reach_trading_or_todo():
    """Active scenario/optimization imports must remain below the business layers."""
    probe = """
import importlib
import sys

for module_name in (
    "ele_trading.scenario",
    "ele_trading.scenario.contracts",
    "ele_trading.scenario.joint_builder",
    "ele_trading.scenario.reduction",
    "ele_trading.optimization",
    "ele_trading.optimization.bess_arbitrage",
    "ele_trading.optimization.bess_model",
    "ele_trading.optimization.contracts",
    "ele_trading.optimization.extraction",
    "ele_trading.optimization.mpc_bess",
    "ele_trading.optimization.objectives",
    "ele_trading.optimization.risk",
    "ele_trading.optimization.solver",
    "ele_trading.optimization.two_stage_cvar",
):
    importlib.import_module(module_name)

for module_name in sys.modules:
    for prefix in (
        "ele_trading.trading",
        "ele_trading.positions",
        "ele_trading.operations",
        "ele_trading.backtest",
        "ele_trading.markets",
        "ele_trading.demand_response",
    ):
        if module_name == prefix or module_name.startswith(prefix + "."):
            raise AssertionError(module_name)
    if ".todo" in module_name:
        raise AssertionError(module_name)
"""
    completed = subprocess.run(
        [sys.executable, "-c", probe],
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 0, completed.stderr
