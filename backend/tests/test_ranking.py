"""JR-M04: fractional-index backlog ranking.

- Pure helpers (increment / decrement / head_rank / midpoint /
  backfill_rank_at) keep strict betweenness and a bounded length under
  any insertion sequence; the service-level guard rebalances a project
  whenever the budget would be breached.
- POST /work-items/{id}/rank places items via before_id / after_id with
  revision CAS; invalid anchors fail loudly.
- New project items land at the backlog tail.
- SQLite orders ranks bytewise exactly like the PostgreSQL COLLATE "C"
  column (covered cross-database by tests/postgres/test_rank_concurrency).
"""

import random
import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.models.project import Project
from app.models.work_item import WorkItem
from app.work_items.ranking import (
    RANK_ALPHABET,
    RANK_MAX_LENGTH,
    backfill_rank_at,
    decrement,
    head_rank,
    increment,
    midpoint,
)


@pytest_asyncio.fixture
async def client(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _create_item(
    client, project_id: uuid.UUID | None, title: str = "排序事项"
) -> dict:
    payload: dict = {"title": title}
    if project_id is not None:
        payload["project_id"] = str(project_id)
    response = await client.post("/api/v1/work-items", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


# --- pure helpers -------------------------------------------------------


def test_increment_and_decrement_are_strict_neighbours():
    assert increment("") == RANK_ALPHABET[0]
    assert increment("a") > "a"
    assert increment("az") == "b"
    assert increment("zz") == "zz0"
    assert decrement("b") < "b"
    assert decrement("b0") == "a"
    assert decrement("00") == "0"
    assert decrement("0") == ""
    with pytest.raises(ValueError):
        decrement("")


def test_head_rank_is_strictly_before():
    assert head_rank(None) == RANK_ALPHABET[0]
    assert head_rank("") == RANK_ALPHABET[0]
    assert head_rank("b") < "b"
    assert head_rank("0abc") < "0abc"


def test_midpoint_is_strictly_between():
    for before, after in [("a", "c"), ("a", "b"), ("a", "ab"), ("az", "b"), ("0", "1")]:
        mid = midpoint(before, after)
        assert before < mid < after, (before, mid, after)


def test_midpoint_open_ends():
    tail = midpoint("abc", None)
    assert tail > "abc"
    head = midpoint(None, "m0000")
    assert head < "m0000"


def test_midpoint_rejects_wrong_order_and_bad_alphabet():
    with pytest.raises(ValueError):
        midpoint("b", "a")
    with pytest.raises(ValueError):
        midpoint("a", "a")
    with pytest.raises(ValueError):
        increment("!")
    with pytest.raises(ValueError):
        midpoint("a!", "b")


def test_backfill_ranks_are_fixed_width_and_ordered():
    ranks = [backfill_rank_at(i) for i in range(500)]
    assert ranks == sorted(ranks)
    assert len(set(ranks)) == len(ranks)
    assert all(len(rank) == 6 for rank in ranks)


def test_random_insertion_sequences_preserve_order_and_bound_length():
    """Property test: any insertion sequence keeps a strict total order and
    the length budget, rebalancing exactly like the service guard."""

    rng = random.Random(20260928)
    ranks: list[str] = []
    rebalances = 0
    for _ in range(2000):
        position = rng.randint(0, len(ranks))
        try:
            if position == 0:
                new_rank = head_rank(ranks[0]) if ranks else increment("")
            elif position == len(ranks):
                new_rank = increment(ranks[-1])
            else:
                new_rank = midpoint(ranks[position - 1], ranks[position])
        except ValueError:
            # Same contract as commands._compute_rank: normalise then retry.
            ranks = [backfill_rank_at(i) for i in range(len(ranks))]
            rebalances += 1
            if position == 0:
                new_rank = head_rank(ranks[0])
            elif position == len(ranks):
                new_rank = increment(ranks[-1])
            else:
                new_rank = midpoint(ranks[position - 1], ranks[position])
        ranks.insert(position, new_rank)
        assert ranks == sorted(ranks)
        assert len(set(ranks)) == len(ranks)
        assert max(len(rank) for rank in ranks) <= RANK_MAX_LENGTH
    assert rebalances >= 0  # rebalancing is allowed but not required


# --- API behaviour ------------------------------------------------------


@pytest.mark.asyncio
async def test_new_project_items_get_tail_ranks_in_creation_order(client, seed_project):
    first = await _create_item(client, seed_project.id, "一")
    second = await _create_item(client, seed_project.id, "二")

    assert first["rank"] is not None
    assert second["rank"] > first["rank"]
    assert all(len(rank) <= RANK_MAX_LENGTH for rank in (first["rank"], second["rank"]))


@pytest.mark.asyncio
async def test_rank_before_moves_item_in_front_of_anchor(client, seed_project):
    one = await _create_item(client, seed_project.id, "一")
    two = await _create_item(client, seed_project.id, "二")
    three = await _create_item(client, seed_project.id, "三")
    # Creation order: one < two < three (tail ranks).

    response = await client.post(
        f"/api/v1/work-items/{three['id']}/rank", json={"before_id": one["id"]}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    # "before one" puts three strictly in front of one. The first item's
    # tail rank is the minimal '0', so this triggers the rebalance+retry
    # path — re-read the neighbours instead of trusting creation values.
    one_after = (await client.get(f"/api/v1/work-items/{one['id']}")).json()
    two_after = (await client.get(f"/api/v1/work-items/{two['id']}")).json()
    assert body["rank"] < one_after["rank"] < two_after["rank"]
    assert body["revision"] == three["revision"] + 1


@pytest.mark.asyncio
async def test_rank_after_moves_item_behind_anchor(client, seed_project):
    one = await _create_item(client, seed_project.id, "一")
    two = await _create_item(client, seed_project.id, "二")

    response = await client.post(
        f"/api/v1/work-items/{one['id']}/rank", json={"after_id": two["id"]}
    )
    assert response.status_code == 200
    assert response.json()["rank"] > two["rank"]


@pytest.mark.asyncio
async def test_rank_requires_exactly_one_anchor(client, seed_project):
    one = await _create_item(client, seed_project.id)
    two = await _create_item(client, seed_project.id)

    both = await client.post(
        f"/api/v1/work-items/{one['id']}/rank",
        json={"before_id": two["id"], "after_id": two["id"]},
    )
    assert both.status_code == 422
    neither = await client.post(f"/api/v1/work-items/{one['id']}/rank", json={})
    assert neither.status_code == 422


@pytest.mark.asyncio
async def test_rank_rejects_cross_project_anchor(client, db_session, seed_project):
    other_project = Project(name="其他项目", key="OTHER", owner_id=seed_project.owner_id)
    db_session.add(other_project)
    await db_session.commit()
    other_item = await _create_item(client, other_project.id, "别处")
    mine = await _create_item(client, seed_project.id)

    response = await client.post(
        f"/api/v1/work-items/{mine['id']}/rank", json={"before_id": other_item["id"]}
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_rank_rejects_item_without_project(client, seed_project):
    loose = await _create_item(client, None)
    anchored = await _create_item(client, seed_project.id)

    response = await client.post(
        f"/api/v1/work-items/{loose['id']}/rank", json={"before_id": anchored["id"]}
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_rank_unknown_anchor_returns_404(client, seed_project):
    mine = await _create_item(client, seed_project.id)
    response = await client.post(
        f"/api/v1/work-items/{mine['id']}/rank",
        json={"before_id": str(uuid.uuid4())},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_rank_stale_revision_conflicts(client, seed_project):
    one = await _create_item(client, seed_project.id)
    two = await _create_item(client, seed_project.id)

    stale = two["revision"]
    await client.put(
        f"/api/v1/work-items/{two['id']}",
        json={"description": "并发改动", "expected_revision": stale},
    )
    response = await client.post(
        f"/api/v1/work-items/{one['id']}/rank",
        json={"before_id": two["id"], "expected_revision": one["revision"]},
    )
    assert response.status_code == 200
    stale_request = await client.post(
        f"/api/v1/work-items/{two['id']}/rank",
        json={"after_id": one["id"], "expected_revision": stale},
    )
    assert stale_request.status_code == 409


@pytest.mark.asyncio
async def test_sqlite_orders_ranks_bytewise_like_python(client, db_session, seed_project):
    ranks = ["aZ", "a0", "Azz", "zz", "0a"]
    items = []
    for index, rank in enumerate(ranks):
        item = WorkItem(
            title=f"排序 {index}",
            project_id=seed_project.id,
            reporter_id=seed_project.owner_id,
            rank=rank,
        )
        db_session.add(item)
        items.append(item)
    await db_session.commit()

    stored = (
        (
            await db_session.execute(
                select(WorkItem.rank)
                .where(WorkItem.project_id == seed_project.id)
                .order_by(WorkItem.rank.asc())
            )
        )
        .scalars()
        .all()
    )
    assert stored == sorted(ranks)
