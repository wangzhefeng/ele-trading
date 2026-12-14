"""结算后自动对账。"""

from __future__ import annotations

import numpy as np
import pytest

from ele_trading.domain.contracts import BillingStatement
from ele_trading.markets.single_settlement.mode import SINGLE_SETTLEMENT_MODE
from ele_trading.scenario.joint_builder import build_joint_scenarios
from ele_trading.trading.orchestrator import TradingOrchestrator

from tests.trading.providers import (
    CONFIG_YAML,
    DECISION_TIME,
    BESS,
    FixedPositionProvider,
    FixedForecastProvider,
)


pytestmark = pytest.mark.integration


def _run(*, mode=None, billing_statement=None):
    config = SINGLE_SETTLEMENT_MODE.load_config(CONFIG_YAML)
    config.scenario.scenario_count = 2
    orchestrator = TradingOrchestrator(
        data_provider=FixedPositionProvider(),
        forecast_provider=FixedForecastProvider(),
        forecast_registry="registry-v1",
        scenario_builder=build_joint_scenarios,
        market_mode=mode or SINGLE_SETTLEMENT_MODE,
        config=config,
        bess=BESS,
        config_version="config-v1",
    )
    return orchestrator.run(
        decision_time=DECISION_TIME,
        actual_load=np.full(4, 3.0),
        actual_price=np.array([210.0, 240.0, 490.0, 610.0]),
        intraday_start=2,
        billing_statement=billing_statement,
    )


def _statement_from_report(report, **overrides) -> BillingStatement:
    lines = {
        "energy_cost": report.energy_cost,
        "contract_difference": report.contract_difference,
        "long_recovery": report.long_recovery,
        "dr_adjustment": report.dr_adjustment,
        "degradation_cost": report.degradation_cost,
        "execution_adjustment": report.execution_adjustment,
    }
    values = {
        "statement_version": "stmt-2026-07-01",
        "lines": lines,
        "confirmed": True,
        "tolerance": 0.01,
    }
    values.update(overrides)
    return BillingStatement(**values)


def test_pipeline_without_billing_statement_has_no_reconciliation():
    result = _run()
    assert result.reconciliation_report is None


def test_matching_confirmed_statement_passes_reconciliation():
    report = _run().settlement_report
    result = _run(billing_statement=_statement_from_report(report))
    reconciliation = result.reconciliation_report
    assert reconciliation is not None
    assert reconciliation.passed
    assert reconciliation.confirmed
    assert reconciliation.differences == ()


def test_unconfirmed_statement_never_passes():
    report = _run().settlement_report
    result = _run(
        billing_statement=_statement_from_report(report, confirmed=False),
    )
    reconciliation = result.reconciliation_report
    assert reconciliation is not None
    assert not reconciliation.passed


def test_mismatched_billed_amount_is_reported_not_hidden():
    report = _run().settlement_report
    lines = {
        "energy_cost": report.energy_cost + 50.0,
        "contract_difference": report.contract_difference,
        "long_recovery": report.long_recovery,
        "dr_adjustment": report.dr_adjustment,
        "degradation_cost": report.degradation_cost,
        "execution_adjustment": report.execution_adjustment,
    }
    result = _run(
        billing_statement=_statement_from_report(report, lines=lines),
    )
    reconciliation = result.reconciliation_report
    assert reconciliation is not None
    assert not reconciliation.passed
    assert any(d.line_item == "energy_cost" for d in reconciliation.differences)


def test_mode_without_reconciliation_support_fails_explicitly():
    class _BareMode:
        name = "bare"
        settlement = SINGLE_SETTLEMENT_MODE.settlement
        price_roles = SINGLE_SETTLEMENT_MODE.price_roles
        day_ahead_price_role = SINGLE_SETTLEMENT_MODE.day_ahead_price_role
        intraday_price_role = SINGLE_SETTLEMENT_MODE.intraday_price_role

        def load_config(self, path):
            return SINGLE_SETTLEMENT_MODE.load_config(path)

    report = _run().settlement_report
    with pytest.raises(ValueError, match="reconciliation"):
        _run(
            mode=_BareMode(),
            billing_statement=_statement_from_report(report),
        )
