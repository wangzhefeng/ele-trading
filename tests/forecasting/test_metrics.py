"""预测误差与覆盖率。"""

from __future__ import annotations

import pytest


def test_error_and_pinball_metrics_keep_target_unit_and_grain():
    """Dropping unit/grain metadata or using one loss formula must fail."""
    import math

    from ele_trading.forecasting.metrics import (
        mean_absolute_error,
        pinball_loss,
        root_mean_squared_error,
    )

    actual = [1.0, 3.0, 2.0]
    predicted = [2.0, 1.0, 2.0]
    mae = mean_absolute_error(
        actual,
        predicted,
        unit="MW",
        grain="15min",
    )
    rmse = root_mean_squared_error(
        actual,
        predicted,
        unit="MW",
        grain="15min",
    )
    pinball = pinball_loss(
        actual,
        [0.0, 4.0, 2.0],
        quantile=0.9,
        unit="MW",
        grain="15min",
    )

    assert mae.value == pytest.approx(1.0)
    assert rmse.value == pytest.approx(math.sqrt(5.0 / 3.0))
    assert pinball.value == pytest.approx(1.0 / 3.0)
    assert mae.unit == "MW"
    assert mae.target_unit == "MW"
    assert mae.grain == "15min"


def test_coverage_and_direction_metrics_return_ratio_with_target_metadata():
    """Returning percentages without unit semantics must fail evaluation."""
    from ele_trading.forecasting.metrics import (
        direction_accuracy,
        interval_coverage,
    )

    coverage = interval_coverage(
        [1.0, 3.0, 2.0],
        [0.0, 2.0, 2.1],
        [2.0, 4.0, 3.0],
        unit="CNY/MWh",
        grain="monthly",
    )
    direction = direction_accuracy(
        [1.0, 3.0, 2.0, 4.0],
        [1.0, 2.0, 3.0, 4.0],
        unit="CNY/MWh",
        grain="monthly",
    )

    assert coverage.value == pytest.approx(2.0 / 3.0)
    assert direction.value == pytest.approx(2.0 / 3.0)
    assert coverage.unit == "ratio"
    assert coverage.target_unit == "CNY/MWh"
    assert direction.grain == "monthly"


def test_metrics_reject_misaligned_or_invalid_inputs():
    """Silent truncation of evaluation arrays must remain impossible."""
    from ele_trading.forecasting.metrics import (
        interval_coverage,
        mean_absolute_error,
        pinball_loss,
    )

    with pytest.raises(ValueError, match="same non-zero length"):
        mean_absolute_error(
            [1.0],
            [1.0, 2.0],
            unit="MW",
            grain="15min",
        )
    with pytest.raises(ValueError, match="quantile"):
        pinball_loss(
            [1.0],
            [1.0],
            quantile=1.0,
            unit="MW",
            grain="15min",
        )
    with pytest.raises(ValueError, match="lower"):
        interval_coverage(
            [1.0],
            [2.0],
            [0.0],
            unit="MW",
            grain="15min",
        )
