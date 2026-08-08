"""Tests for the anomaly detector."""

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.metrics.anomaly_detection import AnomalyDetector


def _make_db():
    return MagicMock()


class TestAnomalyDetector:
    @pytest.mark.asyncio
    async def test_no_anomalies_when_all_normal(self):
        detector = AnomalyDetector(_make_db())

        detector.db._anon = None
        # Patch the calculator classes used inside detect()
        from app.metrics import anomaly_detection as mod

        ct_calc = MagicMock()
        ct_calc.calculate_for_project = AsyncMock(return_value={"daily": []})
        tp_calc = MagicMock()
        tp_calc.calculate_for_project = AsyncMock(return_value={"trend_pct": 0, "current_count": 0, "previous_count": 0})
        wip_calc = MagicMock()
        wip_calc.get_wip_status = AsyncMock(return_value={"statuses": {}})
        wip_calc.detect_bottlenecks = AsyncMock(return_value={"total_stuck": 0, "bottlenecks": []})
        qt_calc = MagicMock()
        qt_calc.calculate = AsyncMock(return_value={"defect_density": {"trend_pct": 0, "current_count": 0, "previous_count": 0}})

        mod.CycleTimeCalculator = MagicMock(return_value=ct_calc)
        mod.ThroughputCalculator = MagicMock(return_value=tp_calc)
        mod.WIPCalculator = MagicMock(return_value=wip_calc)
        mod.QualityTrendsCalculator = MagicMock(return_value=qt_calc)

        result = await detector.detect(uuid.uuid4())
        assert result["anomaly_count"] == 0
        assert result["anomalies"] == []

    @pytest.mark.asyncio
    async def test_detects_cycle_time_spike_and_throughput_drop(self):
        from app.metrics import anomaly_detection as mod

        detector = AnomalyDetector(_make_db())

        # Cycle time daily values: latest is a big spike (>2 std dev)
        ct_calc = MagicMock()
        ct_calc.calculate_for_project = AsyncMock(return_value={
            "daily": [
                {"p50": 10}, {"p50": 12}, {"p50": 11}, {"p50": 9}, {"p50": 10},
                {"p50": 11}, {"p50": 10}, {"p50": 12}, {"p50": 11}, {"p50": 100},
            ]
        })
        tp_calc = MagicMock()
        tp_calc.calculate_for_project = AsyncMock(return_value={"trend_pct": -50, "current_count": 5, "previous_count": 10})
        wip_calc = MagicMock()
        wip_calc.get_wip_status = AsyncMock(return_value={"statuses": {}})
        wip_calc.detect_bottlenecks = AsyncMock(return_value={"total_stuck": 0, "bottlenecks": []})
        qt_calc = MagicMock()
        qt_calc.calculate = AsyncMock(return_value={"defect_density": {"trend_pct": 0, "current_count": 0, "previous_count": 0}})

        mod.CycleTimeCalculator = MagicMock(return_value=ct_calc)
        mod.ThroughputCalculator = MagicMock(return_value=tp_calc)
        mod.WIPCalculator = MagicMock(return_value=wip_calc)
        mod.QualityTrendsCalculator = MagicMock(return_value=qt_calc)

        result = await detector.detect(uuid.uuid4())
        types = {a["type"] for a in result["anomalies"]}
        assert "cycle_time_spike" in types
        assert "throughput_drop" in types

    @pytest.mark.asyncio
    async def test_ai_analysis_called_when_anomalies(self):
        from app.metrics import anomaly_detection as mod

        ai_service = MagicMock()
        ai_service.chat = AsyncMock(return_value={"root_causes": ["x"]})
        detector = AnomalyDetector(_make_db(), ai_service=ai_service)

        ct_calc = MagicMock()
        ct_calc.calculate_for_project = AsyncMock(return_value={"daily": []})
        tp_calc = MagicMock()
        tp_calc.calculate_for_project = AsyncMock(return_value={"trend_pct": -50, "current_count": 1, "previous_count": 5})
        wip_calc = MagicMock()
        wip_calc.get_wip_status = AsyncMock(return_value={"statuses": {}})
        wip_calc.detect_bottlenecks = AsyncMock(return_value={"total_stuck": 0, "bottlenecks": []})
        qt_calc = MagicMock()
        qt_calc.calculate = AsyncMock(return_value={"defect_density": {"trend_pct": 0, "current_count": 0, "previous_count": 0}})

        mod.CycleTimeCalculator = MagicMock(return_value=ct_calc)
        mod.ThroughputCalculator = MagicMock(return_value=tp_calc)
        mod.WIPCalculator = MagicMock(return_value=wip_calc)
        mod.QualityTrendsCalculator = MagicMock(return_value=qt_calc)

        result = await detector.detect(uuid.uuid4())
        assert result["ai_analysis"] is not None
        assert ai_service.chat.called
