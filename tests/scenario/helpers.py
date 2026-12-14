"""场景契约与两阶段优化的共用样例。"""

from __future__ import annotations

import pandas as pd


ISSUE_TIME = pd.Timestamp("2026-07-01 10:00", tz="Asia/Shanghai")


VALID_TIMES = pd.date_range(
    "2026-07-01 10:15",
    periods=3,
    freq="15min",
    tz="Asia/Shanghai",
)


def _scenario(
    scenario_id: str,
    probability: float,
    trajectories: dict[str, list[float]],
):
    from ele_trading.scenario.contracts import Scenario

    return Scenario(
        scenario_id=scenario_id,
        probability=probability,
        issue_time=ISSUE_TIME,
        trajectories={
            target: pd.Series(values, index=VALID_TIMES[: len(values)])
            for target, values in trajectories.items()
        },
        seed=17,
        source_versions={
            target: f"{target}-v1"
            for target in trajectories
        },
    )


def _scenario_set(scenarios):
    from ele_trading.scenario.contracts import ScenarioSet

    first = scenarios[0]
    targets = tuple(first.trajectories)
    return ScenarioSet(
        horizon=len(next(iter(first.trajectories.values()))),
        valid_time_index=next(iter(first.trajectories.values())).index,
        units={
            target: "CNY/MWh" if target == "price" else "MW"
            for target in targets
        },
        scenarios=tuple(scenarios),
        metadata={"fixture": "phase4"},
    )
