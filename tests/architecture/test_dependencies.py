"""包依赖方向、市场插件隔离与已退役接口边界。"""

from __future__ import annotations

import ast
from importlib.util import resolve_name
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOT = PROJECT_ROOT / "src" / "ele_trading"
UPPER_LAYER_PREFIXES = (
    "ele_trading.trading",
    "ele_trading.positions",
    "ele_trading.operations",
    "ele_trading.backtest",
    "ele_trading.markets",
    "ele_trading.demand_response",
)
FORBIDDEN = {
    "forecasting": UPPER_LAYER_PREFIXES,
    "data_provider": UPPER_LAYER_PREFIXES,
    "domain": (
        "ele_trading.markets",
        "ele_trading.positions",
        "ele_trading.operations",
        "ele_trading.backtest",
        "ele_trading.trading",
        "ele_trading.demand_response",
        "ele_trading.forecasting",
        "ele_trading.scenario",
        "ele_trading.optimization",
        "ele_trading.data_provider",
    ),
    "markets": (
        "ele_trading.positions",
        "ele_trading.operations",
        "ele_trading.backtest",
        "ele_trading.trading",
        "ele_trading.demand_response",
    ),
    "positions": ("ele_trading.trading", "ele_trading.operations", "ele_trading.backtest"),
    "operations": ("ele_trading.trading", "ele_trading.backtest"),
    "trading": ("ele_trading.backtest",),
    "backtest": (),
    # v5 M7：市场数字孪生独立于交易/回测主链与具体市场插件
    "market_simulation": (
        "ele_trading.markets",
        "ele_trading.positions",
        "ele_trading.operations",
        "ele_trading.backtest",
        "ele_trading.trading",
        "ele_trading.demand_response",
        "ele_trading.forecasting",
        "ele_trading.scenario",
    ),
    # v3 M6：用户侧为独立领域能力，只依赖 utils，不得耦合市场主链
    "user_side_dispatch": (
        "ele_trading.markets",
        "ele_trading.positions",
        "ele_trading.operations",
        "ele_trading.backtest",
        "ele_trading.trading",
        "ele_trading.demand_response",
        "ele_trading.forecasting",
        "ele_trading.scenario",
        "ele_trading.data_provider",
    ),
}
CONCRETE_MODE_PREFIXES = (
    "ele_trading.markets.single_settlement",
    "ele_trading.markets.dual_settlement",
)


MAIN_CHAIN_PACKAGES = (
    "positions",
    "operations",
    "demand_response",
    "trading",
    "backtest",
)
REMOVED_ACTIVE_PACKAGES = ("control", "demand", "evaluation")


REMOVED_ACTIVE_UTILITIES = (
    "demand_charge.py",
    "energy_price.py",
    "pv_es_plot.py",
    "bess_charge_discharge_plot.py",
    "plot_ts.py",
)


REMOVED_IMPORT_PREFIXES = tuple(f"ele_trading.{package}" for package in REMOVED_ACTIVE_PACKAGES)


def _imports(path: Path, source: str) -> set[str]:
    """同时检查相对导入、直接导入和 from package import module as alias。"""
    root = PROJECT_ROOT / "src" if path.is_relative_to(SOURCE_ROOT) else PROJECT_ROOT
    package = ".".join(path.relative_to(root).parent.parts)
    modules = set()
    for node in ast.walk(ast.parse(source, filename=str(path))):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = resolve_name("." * node.level + (node.module or ""), package)
            modules.add(module)
            modules.update(f"{module}.{a.name}" for a in node.names if a.name != "*")
    return modules


def _blocked(modules, prefixes):
    return {
        module for module in modules
        if any(module == prefix or module.startswith(prefix + ".") for prefix in prefixes)
    }


def _violations(package: str, forbidden=None) -> list[str]:
    root = SOURCE_ROOT / package
    assert root.is_dir(), root
    prefixes = FORBIDDEN[package] if forbidden is None else forbidden
    return [
        f"{path.relative_to(PROJECT_ROOT)} -> {module}"
        for path in sorted(root.rglob("*.py"))
        if "todo" not in path.relative_to(root).parts
        for module in sorted(_blocked(_imports(path, path.read_text(encoding="utf-8")), prefixes))
    ]


def test_domain_imports_no_upper_layer():
    """domain 是最底层契约：任何指向上层包的 import 必须结构失败。"""
    assert _violations("domain") == []


def test_markets_imports_no_business_layer():
    """markets 规则插件只可依赖 domain/utils，不得依赖业务层与编排层。"""
    assert _violations("markets") == []


def test_positions_does_not_import_upper_layers():
    assert _violations("positions") == []


def test_operations_does_not_import_upper_layers():
    assert _violations("operations") == []


def test_trading_does_not_import_backtest():
    assert _violations("trading") == []


def test_user_side_dispatch_stays_independent():
    """user_side_dispatch 为独立领域能力，不得 import 市场主链（v3 M6）。"""
    assert _violations("user_side_dispatch") == []


def test_market_simulation_stays_independent():
    """market_simulation 不得反向依赖交易、回测或具体市场插件（v5 M7）。"""
    assert (SOURCE_ROOT / "market_simulation").is_dir()
    assert _violations("market_simulation") == []


@pytest.mark.parametrize("package", MAIN_CHAIN_PACKAGES)
def test_main_chain_imports_no_concrete_market_mode(package: str):
    """主链只依赖 markets.protocol / markets.sections（v3 M4 / D-002）。"""
    assert _violations(package, CONCRETE_MODE_PREFIXES) == []


def test_forecasting_package_has_no_import_path_to_trading():
    assert _violations("forecasting") == []


def test_data_provider_package_has_no_import_path_to_trading():
    assert _violations("data_provider") == []


def test_forecasting_dependency_guard_resolves_relative_imports():
    probe = SOURCE_ROOT / "forecasting" / "probe.py"
    modules = _imports(probe, "from ..trading import contracts")
    assert "ele_trading.trading" in _blocked(modules, UPPER_LAYER_PREFIXES)


def test_forecasting_dependency_guard_resolves_imported_trading_alias():
    probe = SOURCE_ROOT / "forecasting" / "probe.py"
    modules = _imports(probe, "from ele_trading import trading as alias")
    assert _blocked(modules, UPPER_LAYER_PREFIXES) == {"ele_trading.trading"}


def test_active_packages_are_removed_and_backtest_owns_backtest_and_metrics():
    """Backtest package owns backtest/metrics and the chain is exposed via the unified app."""
    assert all(not (SOURCE_ROOT / package).exists() for package in REMOVED_ACTIVE_PACKAGES)
    assert (SOURCE_ROOT / "backtest" / "backtest.py").is_file()
    assert (SOURCE_ROOT / "backtest" / "metrics.py").is_file()
    assert (PROJECT_ROOT / "app" / "trading" / "run_pipeline.py").is_file()
    assert not (PROJECT_ROOT / "app" / "evaluation").exists()


def test_active_code_does_not_import_removed_packages_or_todo():
    for root in (SOURCE_ROOT, PROJECT_ROOT / "app", PROJECT_ROOT / "tests"):
        for path in root.rglob("*.py"):
            if "todo" in path.relative_to(root).parts:
                continue
            modules = _imports(path, path.read_text(encoding="utf-8"))
            assert not _blocked(modules, REMOVED_IMPORT_PREFIXES), path
            assert not any("todo" in module.split(".") for module in modules), path


def test_active_utils_exclude_user_side_billing_and_plotting_helpers():
    """Active utils retain generic helpers only."""
    utils_root = SOURCE_ROOT / "utils"
    assert all(not (utils_root / module).exists() for module in REMOVED_ACTIVE_UTILITIES)
    utils_init = (utils_root / "__init__.py").read_text(encoding="utf-8")
    assert "monthly_peak_demand_cost" not in utils_init
    assert "flatten_valley_price_diff" not in utils_init
    assert "plot_strategy_power_detail" not in utils_init


def test_orchestration_has_no_dual_settlement_formulas():
    """双结算公式由市场插件实现，不得回流到交易编排。"""
    trading_root = SOURCE_ROOT / "trading"
    active_files = [
        *trading_root.rglob("*.py"),
        *(PROJECT_ROOT / "app" / "trading").rglob("*.py"),
    ]
    # 双结算公式符号的唯一权威实现是 markets/dual_settlement 插件；
    # 编排层（trading/ 与 app/trading/）不得重新实现或内嵌这些公式。
    prohibited = (
        "compute_settlement_C",
        "compute_settlement_C2",
        "compute_cpen_dayah",
        "DayAheadPlan",
        "q_dayah",
        "Q_dayah",
        "cpen_dayah",
        "alpha_dayah",
    )
    violations = {
        str(path.relative_to(PROJECT_ROOT)): symbol
        for path in active_files
        for symbol in prohibited
        if symbol in path.read_text()
    }
    assert violations == {}
    assert not (trading_root / "todo").exists()
