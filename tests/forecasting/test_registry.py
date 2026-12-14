"""预测注册、路由与公共导出。"""

from __future__ import annotations

import pandas as pd
import pytest

from tests.forecasting.helpers import _request


def test_registry_resolves_exact_target_model_and_version():
    """Resolving a different model version must change the real forecast result."""
    from ele_trading.forecasting.contracts import (
        ForecastResult,
        _valid_time_index,
    )
    from ele_trading.forecasting.registry import ForecastModelRegistry

    class ConstantModel:
        def __init__(self, value: float, version: str) -> None:
            self.value = value
            self.version = version

        def forecast(self, request):
            index = _valid_time_index(request)
            point = pd.Series(self.value, index=index, dtype=float)
            return ForecastResult(
                request=request,
                point=point,
                quantiles={
                    level: point.copy()
                    for level in request.quantiles
                },
                unit="MW",
                model_version=self.version,
                feature_as_of=request.issue_time,
            )

    registry = ForecastModelRegistry()
    registry.register(
        "load",
        "constant",
        "v1",
        ConstantModel(1.0, "v1"),
    )
    registry.register(
        "load",
        "constant",
        "v2",
        ConstantModel(2.0, "v2"),
        default=True,
    )

    exact = registry.resolve("load", "constant", "v1")
    default = registry.resolve("load", "default", None)

    assert exact.forecast(_request("load")).point.tolist() == [1.0, 1.0]
    assert default.forecast(_request("load")).point.tolist() == [2.0, 2.0]


def test_registry_rejects_unknown_target_and_missing_model_explicitly():
    """A silent overall-mean fallback must not mask registry mistakes."""
    from ele_trading.forecasting.registry import (
        ForecastModelNotFoundError,
        ForecastModelRegistry,
        UnknownForecastTargetError,
    )

    registry = ForecastModelRegistry()

    with pytest.raises(UnknownForecastTargetError, match="unknown"):
        registry.resolve("unknown", "default", None)
    with pytest.raises(ForecastModelNotFoundError, match="price"):
        registry.resolve("price", "default", None)


def test_provider_generic_path_supports_every_target_and_typed_methods_delegate():
    """A target-specific provider branch that skips generic resolution must fail."""
    from ele_trading.forecasting.contracts import (
        ForecastResult,
        _valid_time_index,
    )
    from ele_trading.forecasting.provider import ForecastProvider
    from ele_trading.forecasting.registry import ForecastModelRegistry

    class TargetModel:
        def forecast(self, request):
            index = _valid_time_index(request)
            point = pd.Series(
                float(len(request.target)),
                index=index,
            )
            return ForecastResult(
                request=request,
                point=point,
                quantiles={
                    level: point.copy()
                    for level in request.quantiles
                },
                unit="MW" if request.target != "price" else "CNY/MWh",
                model_version=f"{request.target}-v1",
                feature_as_of=request.issue_time,
            )

    registry = ForecastModelRegistry()
    targets = ("weather", "price", "load", "wind_power", "pv_power")
    for target in targets:
        registry.register(
            target,
            "target-model",
            "v1",
            TargetModel(),
            default=True,
        )
    provider = ForecastProvider(registry)
    typed_methods = {
        "weather": provider.get_weather_forecast,
        "price": provider.get_price_forecast,
        "load": provider.get_load_forecast,
        "wind_power": provider.get_wind_power_forecast,
        "pv_power": provider.get_pv_power_forecast,
    }

    for target in targets:
        request = _request(target)
        generic = provider.forecast(request)
        typed = typed_methods[target](request)
        assert generic.request is request
        assert typed.point.equals(generic.point)
        assert typed.model_version == f"{target}-v1"


def test_provider_uses_requested_model_version_without_fallback():
    """Ignoring request model identity must not select a default model silently."""
    from ele_trading.forecasting.provider import ForecastProvider
    from ele_trading.forecasting.registry import (
        ForecastModelNotFoundError,
        ForecastModelRegistry,
    )

    provider = ForecastProvider(ForecastModelRegistry())
    request = _request(
        "price",
        model_name="seasonal",
        model_version="missing-v9",
    )

    with pytest.raises(ForecastModelNotFoundError, match="missing-v9"):
        provider.forecast(request)


def test_forecasting_apis_are_publicly_exported():
    """Hiding forecast APIs in implementation modules must fail consumers."""
    from ele_trading import forecasting

    for name in (
        "ForecastProvider",
        "ForecastModelRegistry",
        "WeatherBaselineModel",
        "PriceForecastModel",
        "LoadForecastModel",
        "RenewablePowerForecastModel",
        "ForecastMetric",
        "mean_absolute_error",
        "reconcile_hierarchy",
    ):
        assert getattr(forecasting, name) is not None


def test_arima_request_model_is_exported_from_forecasting_package():
    """A request-oriented model hidden from the public package is not usable API."""
    from ele_trading import forecasting
    from ele_trading.forecasting.price_forecast import ARIMAForecastModel

    assert forecasting.ARIMAForecastModel is ARIMAForecastModel
