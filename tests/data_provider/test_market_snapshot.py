"""市场数据快照、加载与公开契约。"""

from __future__ import annotations

import ast
from pathlib import Path

import pandas as pd
import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[2]


SOURCE_ROOT = PROJECT_ROOT / "src" / "ele_trading"


def _market_frame(*, future_observation: bool = False) -> pd.DataFrame:
    timestamps = pd.date_range(
        "2026-07-01 00:00",
        periods=3,
        freq="15min",
        tz="Asia/Shanghai",
    )
    if future_observation:
        timestamps = timestamps + pd.Timedelta(hours=1)
    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "price": [300.0, 310.0, 320.0],
            "is_observation": True,
        }
    )


def _market_snapshot(frame: pd.DataFrame, **overrides):
    from ele_trading.data_provider.contracts import MarketDataSnapshot

    values = {
        "market": "mengxi",
        "scope_type": "market",
        "scope_id": "mengxi",
        "as_of": pd.Timestamp("2026-07-01 00:30", tz="Asia/Shanghai"),
        "frame": frame,
        "version": "market-data-v1",
        "quality_flags": (),
    }
    values.update(overrides)
    return MarketDataSnapshot(**values)


def test_market_data_snapshot_accepts_traceable_observations():
    snapshot = _market_snapshot(_market_frame())

    assert snapshot.version == "market-data-v1"
    assert snapshot.frame["timestamp"].dt.tz is not None


def test_market_data_snapshot_requires_timezone_aware_as_of():
    with pytest.raises(ValueError, match="as_of.*timezone"):
        _market_snapshot(
            _market_frame(),
            as_of=pd.Timestamp("2026-07-01 00:30"),
        )


def test_market_data_snapshot_requires_timezone_aware_timestamps():
    frame = _market_frame()
    frame["timestamp"] = frame["timestamp"].dt.tz_localize(None)

    with pytest.raises(ValueError, match="timestamp.*timezone"):
        _market_snapshot(frame)


@pytest.mark.parametrize("mutation", ["unordered", "duplicate"])
def test_market_data_snapshot_rejects_unordered_or_duplicate_timestamps(mutation: str):
    """Sorting or uniqueness validation removal must admit ambiguous market rows."""
    frame = _market_frame()
    if mutation == "unordered":
        frame = frame.iloc[[1, 0, 2]].reset_index(drop=True)
    else:
        frame.loc[1, "timestamp"] = frame.loc[0, "timestamp"]

    with pytest.raises(ValueError, match=mutation):
        _market_snapshot(frame)


def test_market_data_snapshot_rejects_observations_after_as_of():
    with pytest.raises(ValueError, match="newer than as_of"):
        _market_snapshot(_market_frame(future_observation=True))


def test_market_data_snapshot_allows_future_non_observation_rows():
    frame = _market_frame(future_observation=True)
    frame["is_observation"] = False

    snapshot = _market_snapshot(frame)

    assert len(snapshot.frame) == 3


@pytest.mark.parametrize("invalid_value", [None, "false", 0])
def test_market_data_snapshot_rejects_non_boolean_observation_flags(
    invalid_value,
):
    """Only a real boolean False may exempt a future row from the as_of cutoff."""
    frame = _market_frame(future_observation=True)
    frame["is_observation"] = [False, invalid_value, False]

    with pytest.raises(ValueError, match="is_observation"):
        _market_snapshot(frame)


def test_market_data_snapshot_requires_observation_flag_column():
    """Omitting observation provenance must not silently classify future rows."""
    frame = _market_frame().drop(columns="is_observation")

    with pytest.raises(ValueError, match="is_observation"):
        _market_snapshot(frame)


def test_trading_dataset_builds_market_snapshot_without_archived_dependency():
    from ele_trading.data_provider.contracts import MarketDataSnapshot
    from ele_trading.data_provider.market_data import build_trading_case_dataset

    index = pd.date_range(
        "2026-07-01 00:00",
        periods=3,
        freq="15min",
        tz="Asia/Shanghai",
    )
    load_df = pd.DataFrame(
        {
            "timestamp": index,
            "load_kw": [100.0, 120.0, 90.0],
            "quality_score": [1.0, 0.9, 1.0],
        }
    )
    pv_series = pd.Series([10.0, 20.0, 0.0], index=index)
    wind_series = pd.Series([5.0, 5.0, 5.0], index=index)
    prices = pd.DataFrame(
        {
            "timestamp": index,
            "buy_price": [0.5, 0.6, 0.4],
            "sell_price": [0.2, 0.2, 0.2],
        }
    )

    snapshot = build_trading_case_dataset(
        load_df,
        pv_series,
        wind_series,
        prices,
        market="mengxi",
        scope_type="portfolio",
        scope_id="demo",
        as_of=index[-1],
        version="fixture-v1",
    )

    assert isinstance(snapshot, MarketDataSnapshot)
    assert snapshot.version == "fixture-v1"
    assert list(snapshot.frame.columns) == [
        "timestamp",
        "load_forecast_kw",
        "pv_forecast_kw",
        "wind_forecast_kw",
        "price_forecast",
        "scenario_id",
        "availability_flag",
        "quality_score",
        "is_observation",
    ]

    market_data_path = SOURCE_ROOT / "data_provider" / "market_data.py"
    tree = ast.parse(
        market_data_path.read_text(encoding="utf-8"),
        filename=str(market_data_path),
    )
    imports = [
        module
        for node in ast.walk(tree)
        for module in (
            [alias.name for alias in node.names]
            if isinstance(node, ast.Import)
            else [node.module]
            if isinstance(node, ast.ImportFrom) and node.module
            else []
        )
    ]
    assert not any("todo" in module or "investment" in module for module in imports)


def test_market_csv_loader_returns_versioned_snapshot(tmp_path: Path):
    """Returning a bare DataFrame must lose the as_of and version lineage."""
    from ele_trading.data_provider.market_data import load_market_data_csv

    source = tmp_path / "market.csv"
    _market_frame().to_csv(source, index=False)

    snapshot = load_market_data_csv(
        source,
        market="mengxi",
        scope_type="market",
        scope_id="mengxi",
        as_of=pd.Timestamp("2026-07-01 00:30", tz="Asia/Shanghai"),
        version="fixture-v1",
    )

    assert snapshot.version == "fixture-v1"
    assert snapshot.as_of == pd.Timestamp(
        "2026-07-01 00:30",
        tz="Asia/Shanghai",
    )
    assert snapshot.frame["price"].tolist() == [300.0, 310.0, 320.0]


def test_observed_power_csv_uses_clear_active_contract(tmp_path: Path):
    """Observed load/renewable input must not reuse investment profile types."""
    from ele_trading.data_provider.market_data import (
        load_observed_power_series,
    )
    from ele_trading.data_provider.schemas import ObservedPowerSeries

    source = tmp_path / "observed-load.csv"
    pd.DataFrame(
        {
            "timestamp": pd.date_range(
                "2026-07-01 00:00",
                periods=3,
                freq="15min",
                tz="Asia/Shanghai",
            ),
            "load_kw": [100.0, 110.0, 105.0],
        }
    ).to_csv(source, index=False)

    observed = load_observed_power_series(
        source,
        value_col="load_kw",
        unit="kW",
    )

    assert isinstance(observed, ObservedPowerSeries)
    assert observed.values.name == "load_kw"
    assert observed.values.tolist() == [100.0, 110.0, 105.0]
    assert observed.unit == "kW"
    assert observed.source == str(source)


def test_active_data_provider_has_no_investment_profile_api():
    """The trading data API must not re-export project planning helpers."""
    import ele_trading.data_provider as data_provider
    from ele_trading.data_provider import schemas

    forbidden_names = {
        "LoadProfileBuildConfig",
        "LoadProfileResult",
        "PVProfileConfig",
        "WindProfileConfig",
        "RenewableProfileResult",
        "build_daily_energy_targets",
        "build_load_profile",
        "build_load_profile_from_raw",
        "fill_missing_days_by_reference",
        "fill_missing_load_by_daily_energy",
        "load_load_profile",
        "load_load_profile_build_config",
        "load_pv_profile_config",
        "load_renewable_profile",
        "load_wind_profile_config",
        "read_load_excel_folder",
        "save_load_profile",
        "shift_history_profile",
        "smooth_history_shape",
    }

    assert not (
        forbidden_names
        & (
            set(vars(data_provider))
            | set(vars(schemas))
        )
    )
    assert not (SOURCE_ROOT / "data_provider" / "load_profile.py").exists()


def test_active_data_provider_exposes_authority_modules():
    from ele_trading.data_provider import (
        MarketDataSnapshot,
        asset_data,
        market_data,
        quality,
        weather_data,
    )

    assert MarketDataSnapshot is not None
    assert market_data.__name__.endswith(".market_data")
    assert weather_data.__name__.endswith(".weather_data")
    assert asset_data.__name__.endswith(".asset_data")
    assert quality.__name__.endswith(".quality")
