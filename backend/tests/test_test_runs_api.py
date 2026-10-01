"""Test runs API tests: CRUD, results."""

import uuid

import httpx
import pytest



async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_test_run_create_and_list(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/test-runs/", json={
            "project_id": pid,
            "name": "Regression Run",
            "results": [
                {"status": "passed", "work_item_id": str(uuid.uuid4())},
                {"status": "failed", "work_item_id": str(uuid.uuid4())},
            ],
        })
        assert r.status_code == 201
        rid = r.json()["id"]
        assert len(r.json()["results"]) == 2

        r = await c.get(f"/api/v1/test-runs/?project_id={pid}")
        assert r.status_code == 200
        assert any(t["id"] == rid for t in r.json())


@pytest.mark.asyncio
async def test_test_run_get_detail(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/test-runs/", json={
            "project_id": pid,
            "name": "Detail Run",
        })
        rid = r.json()["id"]

        r = await c.get(f"/api/v1/test-runs/{rid}")
        assert r.status_code == 200
        assert r.json()["name"] == "Detail Run"


@pytest.mark.asyncio
async def test_test_run_update(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/test-runs/", json={
            "project_id": pid,
            "name": "Update Run",
        })
        rid = r.json()["id"]

        r = await c.put(f"/api/v1/test-runs/{rid}", json={
            "description": "Updated desc",
        })
        assert r.status_code == 200
        assert r.json()["description"] == "Updated desc"


@pytest.mark.asyncio
async def test_test_run_delete(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/test-runs/", json={
            "project_id": pid,
            "name": "Delete Run",
        })
        rid = r.json()["id"]

        r = await c.delete(f"/api/v1/test-runs/{rid}")
        assert r.status_code == 204


@pytest.mark.asyncio
async def test_failed_result_creates_defect_back_link(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/test-runs/", json={
            "project_id": pid,
            "name": "Defect Run",
        })
        rid = r.json()["id"]

        r = await c.post(f"/api/v1/test-runs/{rid}/results", json={
            "status": "failed",
            "actual_result": "保存按钮无响应",
            "create_bug_on_failure": True,
        })
        assert r.status_code == 201
        result_body = r.json()
        bug_id = result_body["bug_work_item_id"]
        assert bug_id is not None
        assert result_body["executed_at"] is not None

        r = await c.get(f"/api/v1/work-items/{bug_id}")
        assert r.status_code == 200
        bug = r.json()
        assert bug["type"] == "bug"
        assert bug["project_id"] == pid
        assert "Defect Run" in bug["title"]
        assert bug["description"] == "保存按钮无响应"


@pytest.mark.asyncio
async def test_failed_result_allocates_resolvable_project_key(app_client, seed_project):
    async with await _client(app_client) as c:
        run = await c.post('/api/v1/test-runs/', json={
            'project_id': str(seed_project.id), 'name': 'Key regression',
        })
        result = await c.post(f"/api/v1/test-runs/{run.json()['id']}/results", json={
            'status': 'failed', 'create_bug_on_failure': True,
        })
        assert result.status_code == 201
        bug_id = result.json()['bug_work_item_id']
        bug = (await c.get(f'/api/v1/work-items/{bug_id}')).json()
        assert bug['key'] == f'{seed_project.key}-1'
        resolved = await c.get(f"/api/v1/work-items/by-key/{bug['key']}")
        assert resolved.status_code == 200
        assert resolved.json()['id'] == bug_id


@pytest.mark.parametrize('source_type', ['epic', 'story', 'requirement', 'subtask'])
@pytest.mark.asyncio
async def test_failed_result_preserves_valid_hierarchy(app_client, seed_project, source_type):
    async with await _client(app_client) as c:
        epic = (await c.post('/api/v1/work-items/', json={
            'project_id': str(seed_project.id), 'type': 'epic', 'title': 'Parent epic',
        })).json()
        story = (await c.post('/api/v1/work-items/', json={
            'project_id': str(seed_project.id), 'type': 'story', 'title': 'Source story', 'parent_id': epic['id'],
        })).json()
        source = epic if source_type == 'epic' else story
        if source_type in ('requirement', 'subtask'):
            source = (await c.post('/api/v1/work-items/', json={
                'project_id': str(seed_project.id), 'type': source_type, 'title': 'Source',
                'parent_id': story['id'] if source_type == 'subtask' else epic['id'],
            })).json()
        run = (await c.post('/api/v1/test-runs/', json={
            'project_id': str(seed_project.id), 'name': 'Hierarchy regression', 'work_item_id': source['id'],
        })).json()
        result = await c.post(f"/api/v1/test-runs/{run['id']}/results", json={
            'status': 'failed', 'create_bug_on_failure': True,
        })
        assert result.status_code == 201
        body = result.json()
        bug = (await c.get(f"/api/v1/work-items/{body['bug_work_item_id']}")).json()
        assert bug['parent_id'] == epic['id']
        assert body['work_item_id'] == source['id']
        links = (await c.get(f"/api/v1/work-items/{bug['id']}/links")).json()
        assert any(link['link_type'] == 'relates_to' for link in links)
        # Editing through the normal API must accept the generated hierarchy.
        edited = await c.put(f"/api/v1/work-items/{bug['id']}", json={'parent_id': bug['parent_id']})
        assert edited.status_code == 200, edited.text
