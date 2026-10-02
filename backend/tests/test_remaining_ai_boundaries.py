"""Real transaction negative boundaries for remaining AI acceptance."""
# ruff: noqa: F811 -- Imported pytest fixtures are injected by matching names.
import uuid
import json
from app.ai.service import AIService, get_ai_service
from app.main import app
from app.ai.providers.e2e_stub import E2EStubProvider
import pytest
from sqlalchemy import select
from app.ai.decisions import project_decision_metrics
from app.models.ai_draft import AIDraft
from app.models.work_item import WorkItem
from test_ai_requirement_drafts import ai_requirement_stub, committed_api, _client, _create_item  # noqa: F401

@pytest.mark.asyncio
@pytest.mark.parametrize('invalid', ['stale', 'cycle', 'type'])
async def test_decomposition_negative_boundaries(db_session, committed_api, seed_project, ai_requirement_stub, invalid):
    async with await _client(committed_api) as client:
        parent = await _create_item(client, seed_project.id)
        generated = await client.post(f"/api/v1/work-items/{parent['id']}/ai/decomposition-drafts", json={'mode': 'children'})
        assert generated.status_code == 200
        draft = generated.json()
        if invalid == 'stale':
            changed = await client.put(f"/api/v1/work-items/{parent['id']}", json={'title': 'new source', 'expected_revision': parent['revision']})
            assert changed.status_code == 200
            result = await client.post(f"/api/v1/work-items/ai-drafts/{draft['id']}/decomposition/decision", json={'decision': 'accept', 'expected_revision': draft['revision'], 'selected_fields': [row['id'] for row in draft['payload']['items']], 'operation_id': 'stale-parent'})
            assert result.status_code == 409, result.text
        else:
            items = draft['payload']['items']
            if invalid == 'cycle':
                items[0]['depends_on'] = [items[1]['id']]
            else:
                items[1]['type'] = 'epic'
            result = await client.put(f"/api/v1/work-items/ai-drafts/{draft['id']}/decomposition", json={'expected_revision': draft['revision'], 'items': items})
            assert result.status_code == 422, result.text
        assert list((await db_session.scalars(select(WorkItem).where(WorkItem.parent_id == uuid.UUID(parent['id'])))).all()) == []
        saved = await db_session.get(AIDraft, uuid.UUID(draft['id']))
        assert saved.status == 'pending' and saved.revision == draft['revision']

@pytest.mark.asyncio
async def test_triage_statistics_tracks_adoption_and_replay_once(db_session, committed_api, seed_project, ai_requirement_stub):
    project_id = seed_project.id
    class TriageProvider(E2EStubProvider):
        async def chat_completion(self, messages, **kwargs):
            return json.dumps({'recommendations': [], 'suggested_type': 'bug', 'suggested_priority': 'high'})
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=TriageProvider())
    async with await _client(committed_api) as client:
        item = await _create_item(client, project_id)
        response = await client.post(f"/api/v1/work-items/{item['id']}/ai/triage-drafts")
        assert response.status_code == 200, response.text
        draft = response.json()
        before = await project_decision_metrics(db_session, project_id)
        reviewed = await client.put(f"/api/v1/work-items/ai-drafts/{draft['id']}/triage", json={'expected_revision': draft['revision'], 'type': 'bug', 'priority': 'high'})
        assert reviewed.status_code == 200, reviewed.text
        request = {'decision': 'accept', 'expected_revision': reviewed.json()['revision'], 'selected_fields': ['type', 'priority'], 'operation_id': 'triage-stat-once'}
        url = f"/api/v1/work-items/ai-drafts/{draft['id']}/triage/decision"
        assert (await client.post(url, json=request)).status_code == 200
        assert (await client.post(url, json=request)).json()['result']['replayed'] is True
        after = await project_decision_metrics(db_session, project_id)
        assert after['decision_count'] == before['decision_count'] + 1
        assert after['by_task_type']['work_item_triage']['decision_count'] == 1
        assert str(draft['id']) in after['by_generation_batch']

@pytest.mark.asyncio
@pytest.mark.parametrize('kind', ['refinement', 'decomposition'])
async def test_current_permission_revocation_blocks_existing_draft(
    db_session, committed_api, seed_project, seed_user, ai_requirement_stub, kind,
):
    from app.models.user import User
    from app.models.team import ProjectMember
    project_id = seed_project.id
    async with await _client(committed_api) as client:
        parent = await _create_item(client, project_id)
        generated = await client.post(f"/api/v1/work-items/{parent['id']}/ai/{kind}-drafts", json={'mode': 'children'} if kind == 'decomposition' else None)
        assert generated.status_code == 200, generated.text
        draft = generated.json()
        replacement = User(username=f'newowner-{uuid.uuid4().hex}', email=f'{uuid.uuid4().hex}@example.test')
        db_session.add(replacement)
        await db_session.flush()
        seed_project.owner_id = replacement.id
        member = await db_session.scalar(select(ProjectMember).where(ProjectMember.project_id == project_id, ProjectMember.user_id == seed_user.id))
        if member:
            member.role = 'viewer'
        else:
            db_session.add(ProjectMember(project_id=project_id, user_id=seed_user.id, role='viewer'))
        await db_session.commit()
        # Shared test session outlives requests; production uses a fresh session.
        from app.core.permissions import invalidate_permission_cache
        invalidate_permission_cache(db_session)
        fields = ['acceptance_criteria'] if kind == 'refinement' else [row['id'] for row in draft['payload']['items']]
        denied = await client.post(f"/api/v1/work-items/ai-drafts/{draft['id']}/{kind}/decision", json={'decision': 'accept', 'expected_revision': draft['revision'], 'selected_fields': fields, 'operation_id': f'revoked-{kind}'})
        assert denied.status_code == 403, denied.text
        saved = await db_session.get(AIDraft, uuid.UUID(draft['id']))
        assert saved.status == 'pending' and saved.payload == draft['payload']
        source = await db_session.get(WorkItem, uuid.UUID(parent['id']))
        assert source.title == parent['title'] and source.revision == parent['revision']
        assert list((await db_session.scalars(select(WorkItem).where(WorkItem.parent_id == source.id))).all()) == []
        assert (await project_decision_metrics(db_session, project_id))['decision_count'] == 0

@pytest.mark.asyncio
async def test_nl_query_sends_no_hidden_context_and_denies_before_model_call(
    db_session, committed_api, seed_project, seed_user,
):
    from app.models.project import Project
    from app.models.user import User
    class RecordingProvider(E2EStubProvider):
        def __init__(self):
            self.calls = []
        async def chat_completion(self, messages, **kwargs):
            self.calls.append(messages)
            return json.dumps({'rql': "type = 'bug'", 'confidence': 1})
    provider = RecordingProvider()
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    outsider = User(username=f'private-owner-{uuid.uuid4().hex}', email=f'{uuid.uuid4().hex}@example.test')
    db_session.add(outsider)
    await db_session.flush()
    hidden = Project(name='PRIVATE_PROJECT_CANARY', key=f'H{uuid.uuid4().hex[:7]}', owner_id=outsider.id)
    db_session.add(hidden)
    await db_session.flush()
    hidden_id = str(hidden.id)
    db_session.add(WorkItem(project_id=hidden.id, title='PRIVATE_WORK_ITEM_CANARY', type='bug', status='needs_triage'))
    await db_session.commit()
    async with await _client(committed_api) as client:
        visible = await client.post('/api/v1/search/nl-query', json={'project_id': str(seed_project.id), 'query': '查找缺陷'})
        assert visible.status_code == 200, visible.text
        assert len(provider.calls) == 1
        prompt = json.dumps(provider.calls[0], ensure_ascii=False)
        assert 'PRIVATE_WORK_ITEM_CANARY' not in prompt
        assert 'PRIVATE_PROJECT_CANARY' not in prompt and hidden_id not in prompt
        denied = await client.post('/api/v1/search/nl-query', json={'project_id': hidden_id, 'query': '查找缺陷'})
        assert denied.status_code == 403, denied.text
        assert len(provider.calls) == 1

@pytest.mark.asyncio
async def test_decomposition_second_formal_create_failure_rolls_back_request(
    db_session, committed_api, seed_project, ai_requirement_stub, monkeypatch,
):
    from fastapi import HTTPException
    from app.models.work_item import WorkItemLink
    from app.models.ai_draft_adoption import AIDraftAdoption
    from app.models.ai_decision import AIDecisionEvent
    from app.work_items import ai_requirement_drafts as service
    project_id = seed_project.id
    first_created = []
    original_create = service.create_work_item_command
    async def fail_second(*args, **kwargs):
        if first_created:
            raise HTTPException(status_code=503, detail='injected second create failure')
        child = await original_create(*args, **kwargs)
        first_created.append(child.id)
        return child
    async with await _client(committed_api) as client:
        parent = await _create_item(client, project_id)
        draft_response = await client.post(f"/api/v1/work-items/{parent['id']}/ai/decomposition-drafts", json={'mode': 'children'})
        assert draft_response.status_code == 200
        draft = draft_response.json()
        monkeypatch.setattr(service, 'create_work_item_command', fail_second)
        failed = await client.post(f"/api/v1/work-items/ai-drafts/{draft['id']}/decomposition/decision", json={'decision': 'accept', 'expected_revision': draft['revision'], 'selected_fields': [row['id'] for row in draft['payload']['items']], 'operation_id': 'second-create-fails'})
        assert failed.status_code == 503, failed.text
    assert len(first_created) == 1  # the first formal writer ran before failure
    assert await db_session.get(WorkItem, first_created[0]) is None
    assert list((await db_session.scalars(select(WorkItem).where(WorkItem.parent_id == uuid.UUID(parent['id'])))).all()) == []
    assert list((await db_session.scalars(select(WorkItemLink))).all()) == []
    assert list((await db_session.scalars(select(AIDraftAdoption).where(AIDraftAdoption.draft_id == uuid.UUID(draft['id'])))).all()) == []
    assert list((await db_session.scalars(select(AIDecisionEvent).where(AIDecisionEvent.subject_id == uuid.UUID(draft['id'])))).all()) == []
    saved = await db_session.get(AIDraft, uuid.UUID(draft['id']))
    assert saved.status == 'pending' and saved.revision == draft['revision'] and saved.payload == draft['payload']

@pytest.mark.asyncio
async def test_invalid_generated_rql_stops_before_compile_and_work_item_execution(
    db_session, committed_api, seed_project, monkeypatch,
):
    from unittest.mock import Mock
    from app.search import router as search_router
    class InvalidRqlProvider(E2EStubProvider):
        async def chat_completion(self, messages, **kwargs):
            return json.dumps({'rql': "type = 'bug'; DROP TABLE work_items"})
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=InvalidRqlProvider())
    compile_spy = Mock(side_effect=AssertionError('invalid RQL reached compiler'))
    monkeypatch.setattr(search_router, 'compile_rql', compile_spy)
    statements = []
    original_execute = db_session.execute
    original_scalar = db_session.scalar
    async def record_execute(statement, *args, **kwargs):
        statements.append(str(statement))
        return await original_execute(statement, *args, **kwargs)
    async def record_scalar(statement, *args, **kwargs):
        statements.append(str(statement))
        return await original_scalar(statement, *args, **kwargs)
    monkeypatch.setattr(db_session, 'execute', record_execute)
    monkeypatch.setattr(db_session, 'scalar', record_scalar)
    async with await _client(committed_api) as client:
        result = await client.post('/api/v1/search/nl-query', json={'project_id': str(seed_project.id), 'query': '查找缺陷'})
        assert result.status_code == 422, result.text
        assert result.json()['detail']['code'] == 'ai_invalid_rql'
    compile_spy.assert_not_called()
    # Permission, feature configuration, and project-key SQL are legitimate.
    assert statements
    assert all('work_items' not in statement.lower() for statement in statements)
