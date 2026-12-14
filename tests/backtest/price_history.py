"""分位预测回测与性能测试共用的价格序列。"""

from __future__ import annotations

import numpy as np
import pandas as pd


TZ = "Asia/Shanghai"


def _synthetic_history(days: int) -> pd.DataFrame:
    """确定性合成历史：日内形态 + 周末下调（LightGBM 可学习，naive 不能）。"""
    index = pd.date_range(
        "2026-05-25 00:00", periods=96 * days, freq="15min", tz=TZ
    )
    quarter = index.hour * 4 + index.minute // 15
    shape = 300.0 + 200.0 * np.sin((quarter - 20) / 96 * 2 * np.pi)
    weekend = np.asarray(index.dayofweek >= 5, dtype=float)
    rng = np.random.default_rng(11)
    price = shape - 80.0 * weekend + rng.normal(0.0, 5.0, len(index))
    return pd.DataFrame({"p_real": price}, index=index)
