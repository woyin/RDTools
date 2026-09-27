"""The default Compose stack starts the durable inbox consumer privately."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml


@pytest.mark.ai_native_webhook
def test_compose_runs_worker_after_api_migration_and_healthcheck():
    compose_path = Path(__file__).resolve().parents[2] / "compose.yaml"
    compose = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    backend = compose["services"]["backend"]
    worker = compose["services"]["worker"]

    assert worker["entrypoint"] == ["python", "-m", "app.execution.worker"]
    assert worker["environment"] == backend["environment"]
    assert worker["depends_on"]["backend"]["condition"] == "service_healthy"
    assert "ports" not in worker
