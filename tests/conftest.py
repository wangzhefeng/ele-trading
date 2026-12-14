"""交易样例只在 pytest 临时目录生成，不复用本地行情或结果。"""

from pathlib import Path
import shutil

import pytest


@pytest.fixture(scope="session")
def trading_samples(tmp_path_factory):
    from ele_trading.trading import demo_fixtures

    directory = tmp_path_factory.mktemp("samples") / "data" / "trading"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(demo_fixtures, "DATA_DIR", directory)
        demo_fixtures.main(seed=42, days=30, start="2026-07-01")
    return directory


@pytest.fixture(scope="session")
def demo_root(trading_samples):
    # 入口根据 __file__ 查找数据和配置；保留真实目录结构以验证脚本路径。
    project = Path(__file__).resolve().parents[1]
    root = trading_samples.parents[1]
    for relative in ("app", "configs", "src/ele_trading"):
        shutil.copytree(project / relative, root / relative, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(project / "tests/fixtures/prices", trading_samples / "prices")
    return root


@pytest.fixture
def sample_dataset():
    """24 小时 × 10×10 格点的小型模拟数据集。"""
    from ele_trading.data_provider.weather_io import make_sample_weather_dataset

    return make_sample_weather_dataset(n_times=24, seed=42)


@pytest.fixture
def sample_load():
    """30 天逐小时模拟负荷数据。"""
    from ele_trading.data_provider.weather_io import make_sample_load_data

    return make_sample_load_data(n_times=24 * 30, seed=42)
