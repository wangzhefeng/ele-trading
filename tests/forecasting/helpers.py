"""预测请求与交付时点样例。"""

from __future__ import annotations

import pandas as pd


ISSUE_TIME = pd.Timestamp("2026-07-01 10:00", tz="Asia/Shanghai")


def _request(target: str, **overrides):
    from ele_trading.forecasting.contracts import ForecastRequest

    values = {
        "target": target,
        "scope_type": "site",
        "scope_id": "north-1",
        "horizon": 2,
        "frequency": "15min",
        "issue_time": ISSUE_TIME,
        "quantiles": (0.1, 0.9),
    }
    values.update(overrides)
    return ForecastRequest(**values)


def _valid_times(request) -> pd.DatetimeIndex:
    from ele_trading.forecasting.contracts import _valid_time_index

    return _valid_time_index(request)
