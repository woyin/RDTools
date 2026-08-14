"""Extra coverage tests for app.lean_kanban.router.

Targets uncovered paths: board creation with swimlanes, 404 branches of all
board/column/move/metrics endpoints, column update/delete, card moves, and
lean metrics computation with recorded card moves.
"""

import uuid
from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.models.lean_kanban import KanbanCardMove, KanbanColumn
from app.models.work_item import WorkItem


@pytest_asyncio.fixture
async def client(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


async def _create_board(client, project_id, **extra):
    payload = {"name": "Board", "project_id": str(project_id)}
    payload.update(extra)
    res = await client.post("/api/v1/kanban/boards", json=payload)
    assert res.status_code == 201, res.text
    return res.json()["id"]


@pytest.mark.asyncio
class TestBoardExtras:
    async def test_create_board_with_custom_columns_and_swimlanes(self, client, db_session, seed_project):
        board_id = await _create_board(
            client,
            seed_project.id,
            columns=[
                {"name": "Backlog", "status_key": "needs_triage", "sort_order": 0},
                {"name": "Doing", "status_key": "in_progress", "wip_limit": 2, "sort_order": 0},
            ],
            swimlanes=[
                {"name": "Urgent", "color": "#ff0000", "sort_order": 0,
                 "filter_priority": "high", "filter_type": "bug"},
                {"name": "Normal", "sort_order": 0},
            ],
        )
        res = await client.get(f"/api/v1/kanban/boards/{board_id}")
        assert res.status_code == 200
        data = res.json()
        assert {c["name"] for c in data["columns"]} == {"Backlog", "Doing"}
        assert {s["name"] for s in data["swimlanes"]} == {"Urgent", "Normal"}

        res = await client.get(
            "/api/v1/kanban/boards", params={"project_id": str(seed_project.id)}
        )
        assert res.status_code == 200
        entry = next(b for b in res.json() if b["id"] == board_id)
        assert entry["column_count"] == 2
        assert entry["swimlane_count"] == 2

    async def test_update_board_success(self, client, seed_project):
        board_id = await _create_board(client, seed_project.id)
        res = await client.put(
            f"/api/v1/kanban/boards/{board_id}",
            json={"name": "Renamed Board", "is_active": False, "show_cfd": False},
        )
        assert res.status_code == 200
        assert res.json()["name"] == "Renamed Board"

    async def test_delete_board_success(self, client, seed_project):
        board_id = await _create_board(client, seed_project.id)
        res = await client.delete(f"/api/v1/kanban/boards/{board_id}")
        assert res.status_code == 204
        res = await client.get(f"/api/v1/kanban/boards/{board_id}")
        assert res.status_code == 404

    async def test_get_board_404(self, client):
        res = await client.get(f"/api/v1/kanban/boards/{uuid.uuid4()}")
        assert res.status_code == 404

    async def test_update_board_404(self, client):
        res = await client.put(f"/api/v1/kanban/boards/{uuid.uuid4()}", json={"name": "X"})
        assert res.status_code == 404

    async def test_delete_board_404(self, client):
        res = await client.delete(f"/api/v1/kanban/boards/{uuid.uuid4()}")
        assert res.status_code == 404


@pytest.mark.asyncio
class TestColumnExtras:
    async def test_add_column_success(self, client, seed_project):
        board_id = await _create_board(client, seed_project.id)
        res = await client.post(
            f"/api/v1/kanban/boards/{board_id}/columns",
            json={"name": "Review", "status_key": "needs_review", "wip_limit": 2,
                  "color": "#0000ff", "sort_order": 9, "is_done_column": False},
        )
        assert res.status_code == 201
        assert res.json()["name"] == "Review"

    async def test_add_column_board_404(self, client):
        res = await client.post(
            f"/api/v1/kanban/boards/{uuid.uuid4()}/columns",
            json={"name": "C", "status_key": "in_progress"},
        )
        assert res.status_code == 404

    async def test_update_column_success(self, client, seed_project):
        board_id = await _create_board(client, seed_project.id)
        detail = (await client.get(f"/api/v1/kanban/boards/{board_id}")).json()
        col = detail["columns"][0]

        res = await client.put(
            f"/api/v1/kanban/boards/{board_id}/columns/{col['id']}",
            json={"name": "Renamed", "wip_limit": 7, "color": "#00ff00", "is_blocked_column": True},
        )
        assert res.status_code == 200
        assert res.json()["id"] == col["id"]

        detail = (await client.get(f"/api/v1/kanban/boards/{board_id}")).json()
        updated = next(c for c in detail["columns"] if c["id"] == col["id"])
        assert updated["name"] == "Renamed"
        assert updated["wip_limit"] == 7
        assert updated["is_blocked_column"] is True

    async def test_update_column_board_404(self, client):
        res = await client.put(
            f"/api/v1/kanban/boards/{uuid.uuid4()}/columns/{uuid.uuid4()}",
            json={"name": "X"},
        )
        assert res.status_code == 404

    async def test_update_column_not_found(self, client, seed_project):
        board_id = await _create_board(client, seed_project.id)
        res = await client.put(
            f"/api/v1/kanban/boards/{board_id}/columns/{uuid.uuid4()}",
            json={"name": "X"},
        )
        assert res.status_code == 404

    async def test_delete_column_success(self, client, db_session, seed_project):
        from sqlalchemy import func, select

        board_id = await _create_board(client, seed_project.id)
        detail = (await client.get(f"/api/v1/kanban/boards/{board_id}")).json()
        before = len(detail["columns"])
        col_id = detail["columns"][0]["id"]

        res = await client.delete(f"/api/v1/kanban/boards/{board_id}/columns/{col_id}")
        assert res.status_code == 204

        # Count columns directly; the board's selectin relationship is stale
        # within the shared session after an out-of-band delete.
        count = (
            await db_session.execute(
                select(func.count()).select_from(KanbanColumn).where(
                    KanbanColumn.board_id == uuid.UUID(board_id)
                )
            )
        ).scalar_one()
        assert count == before - 1

    async def test_delete_column_board_404(self, client):
        res = await client.delete(
            f"/api/v1/kanban/boards/{uuid.uuid4()}/columns/{uuid.uuid4()}"
        )
        assert res.status_code == 404

    async def test_delete_column_not_found(self, client, seed_project):
        board_id = await _create_board(client, seed_project.id)
        res = await client.delete(
            f"/api/v1/kanban/boards/{board_id}/columns/{uuid.uuid4()}"
        )
        assert res.status_code == 404


@pytest.mark.asyncio
class TestMoveCard:
    async def test_move_card_success(self, client, db_session, seed_project):
        board_id = await _create_board(client, seed_project.id)
        wi = WorkItem(project_id=seed_project.id, title="Card", status="needs_triage")
        db_session.add(wi)
        await db_session.flush()

        res = await client.post(
            f"/api/v1/kanban/boards/{board_id}/move",
            json={"work_item_id": str(wi.id), "to_column": "in_progress"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["work_item_id"] == str(wi.id)
        assert data["from"] == "needs_triage"
        assert data["to"] == "in_progress"

        await db_session.refresh(wi)
        assert wi.status == "in_progress"

    async def test_move_card_board_404(self, client):
        res = await client.post(
            f"/api/v1/kanban/boards/{uuid.uuid4()}/move",
            json={"work_item_id": str(uuid.uuid4()), "to_column": "done"},
        )
        assert res.status_code == 404

    async def test_move_card_work_item_404(self, client, seed_project):
        board_id = await _create_board(client, seed_project.id)
        res = await client.post(
            f"/api/v1/kanban/boards/{board_id}/move",
            json={"work_item_id": str(uuid.uuid4()), "to_column": "done"},
        )
        assert res.status_code == 404


@pytest.mark.asyncio
class TestMetrics:
    async def test_metrics_board_404(self, client):
        res = await client.get(f"/api/v1/kanban/boards/{uuid.uuid4()}/metrics")
        assert res.status_code == 404

    async def test_metrics_computed_from_moves(self, client, db_session, seed_project, seed_user):
        board_id = await _create_board(client, seed_project.id)
        board_uuid = uuid.UUID(board_id)

        wi = WorkItem(project_id=seed_project.id, title="Measured Card")
        db_session.add(wi)
        await db_session.flush()

        start = datetime(2026, 1, 1, 0, 0, 0)
        db_session.add_all([
            KanbanCardMove(
                board_id=board_uuid, work_item_id=wi.id,
                from_column="needs_triage", to_column="in_progress",
                moved_by_id=seed_user.id, created_at=start,
            ),
            KanbanCardMove(
                board_id=board_uuid, work_item_id=wi.id,
                from_column="in_progress", to_column="done",
                moved_by_id=seed_user.id, created_at=start + timedelta(days=1, hours=12),
            ),
        ])
        await db_session.flush()

        res = await client.get(
            f"/api/v1/kanban/boards/{board_id}/metrics", params={"days": 30}
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["total_moves"] == 2
        assert data["throughput_items"] == 1
        assert data["avg_cycle_time_days"] == 1.5
        assert data["avg_lead_time_days"] == 1.5
        assert data["cycle_time_distribution"] == [1.5]
        assert data["lead_time_distribution"] == [1.5]
        assert data["cfd_data"]["2026-01-01"]["in_progress"] == 1
        assert data["cfd_data"]["2026-01-02"]["done"] == 1

    async def test_metrics_empty_board(self, client, seed_project):
        board_id = await _create_board(client, seed_project.id)
        res = await client.get(f"/api/v1/kanban/boards/{board_id}/metrics")
        assert res.status_code == 200
        data = res.json()
        assert data["total_moves"] == 0
        assert data["avg_cycle_time_days"] == 0
        assert data["cycle_time_distribution"] == []
