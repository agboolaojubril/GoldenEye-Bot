from __future__ import annotations

import os

import pytest

from ai.models import DISCLAIMER
from backend.services.dashboard_service import dashboard_snapshot
from config.settings import load_settings

pytestmark = pytest.mark.skipif(
    os.getenv("GOLDEN_EYE_RUN_MT5_TESTS") != "1",
    reason="Set GOLDEN_EYE_RUN_MT5_TESTS=1 to run live demo MT5 integration tests",
)


def test_dashboard_snapshot_includes_advisory_and_forward_evidence() -> None:
    snapshot = dashboard_snapshot(load_settings())

    assert snapshot["ai"]["available"] is True
    advisory = snapshot["ai"]["advisory"]
    assert advisory["disclaimer"] == DISCLAIMER
    assert advisory["deployment_ready"] is False
    assert advisory["notes"]

    forward = snapshot["forward"]
    assert forward["deployment_ready"] is False
    assert forward["evidence_sufficient"] is False
    assert forward["closed"] >= 0
