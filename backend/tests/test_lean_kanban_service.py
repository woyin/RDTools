"""Unit tests for pure lean-kanban metric and serialization helpers.

Targets the edge branches that integration tests don't reach: missing
start/end timestamps, exception swallowing in duration math, moves without a
timestamp, and None optional fields during serialization.
"""

import uuid
from datetime import datetime, timedelta

from app.lean_kanban.service import (
    avg,
    build_cfd_data,
    durations_days,
    first_move_ts_by_item,
    serialize_board_item,
    serialize_swimlane,
)
from app.models.lean_kanban import KanbanCardMove, KanbanSwimlane
from app.models.work_item import WorkItem


def _move(work_item_id: uuid.UUID, to_column: str, created_at: datetime | None) -> KanbanCardMove:
    return KanbanCardMove(
        work_item_id=work_item_id, to_column=to_column, created_at=created_at
    )


class TestDurationsDays:
    def test_rounds_to_one_decimal(self):
        wid = uuid.uuid4()
        start = datetime(2026, 1, 1, 0, 0, 0)
        end = start + timedelta(days=2, hours=12)  # 2.5 days
        assert durations_days({wid: end}, {wid: start}) == [2.5]

    def test_skips_items_without_start(self):
        wid = uuid.uuid4()
        assert durations_days({wid: datetime(2026, 1, 2)}, {}) == []

    def test_skips_items_without_end(self):
        wid = uuid.uuid4()
        assert durations_days({}, {wid: datetime(2026, 1, 1)}) == []

    def test_skips_none_timestamps(self):
        wid = uuid.uuid4()
        assert durations_days({wid: None}, {wid: None}) == []

    def test_swallows_unexpected_duration_errors(self):
        # Non-datetime values force the (end - start) subtraction to raise,
        # which the helper intentionally swallows rather than propagating.
        wid = uuid.uuid4()
        assert durations_days({wid: "not-a-date"}, {wid: "also-not-a-date"}) == []


class TestAvg:
    def test_empty_list_is_zero(self):
        assert avg([]) == 0

    def test_rounds_to_one_decimal(self):
        assert avg([1.0, 2.0, 4.0]) == 2.3


class TestBuildCfdData:
    def test_accumulates_counts_per_day_and_column(self):
        day = datetime(2026, 1, 1, 10, 0, 0)
        moves = [
            _move(uuid.uuid4(), "in_progress", day),
            _move(uuid.uuid4(), "in_progress", day),
            _move(uuid.uuid4(), "done", day),
        ]
        assert build_cfd_data(moves) == {
            "2026-01-01": {"in_progress": 2, "done": 1},
        }

    def test_groups_by_day(self):
        day1 = datetime(2026, 1, 1, 10, 0, 0)
        day2 = datetime(2026, 1, 2, 10, 0, 0)
        moves = [
            _move(uuid.uuid4(), "done", day1),
            _move(uuid.uuid4(), "done", day2),
        ]
        assert build_cfd_data(moves) == {
            "2026-01-01": {"done": 1},
            "2026-01-02": {"done": 1},
        }

    def test_skips_moves_without_timestamp(self):
        moves = [_move(uuid.uuid4(), "done", None)]
        assert build_cfd_data(moves) == {}


class TestFirstMoveTsByItem:
    def test_keeps_only_first_move_per_item(self):
        wid = uuid.uuid4()
        first = datetime(2026, 1, 1)
        later = datetime(2026, 1, 2)
        moves = [_move(wid, "in_progress", first), _move(wid, "done", later)]
        assert first_move_ts_by_item(moves) == {wid: first}

    def test_filters_by_target_columns(self):
        wid = uuid.uuid4()
        ts = datetime(2026, 1, 1)
        moves = [_move(wid, "needs_triage", ts), _move(wid, "done", ts)]
        assert first_move_ts_by_item(moves, {"done"}) == {wid: ts}


class TestSerialization:
    def test_board_item_none_optional_fields(self):
        item = WorkItem(title="t", status="needs_triage", priority="high", type="task")
        data = serialize_board_item(item)
        assert data["title"] == "t"
        assert data["status"] == "needs_triage"
        assert data["owner_id"] is None
        assert data["created_at"] is None
        assert data["updated_at"] is None

    def test_swimlane_none_assignee(self):
        swimlane = KanbanSwimlane(name="Urgent", color=None, sort_order=0)
        data = serialize_swimlane(swimlane)
        assert data["name"] == "Urgent"
        assert data["filter_assignee_id"] is None
