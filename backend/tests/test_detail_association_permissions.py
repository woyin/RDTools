"""Planning fields must obey the same item scope as detail saves."""
import uuid

import httpx
import pytest

from app.models.component import Component
from app.models.project import Project
from app.models.user import User
from app.models.version import ProjectVersion
from app.models.work_item import WorkItem


@pytest.mark.parametrize('kind', ['components', 'versions'])
@pytest.mark.asyncio
async def test_detail_associations_reject_cross_project_and_invisible_item(db_session, app_client, seed_project, kind):
    outsider = User(username='outsider', email='outsider@example.test')
    db_session.add(outsider)
    await db_session.flush()
    other = Project(name='Other', key='OTHER', owner_id=outsider.id)
    db_session.add(other)
    await db_session.flush()
    own_item = WorkItem(title='Own', project_id=seed_project.id)
    hidden = WorkItem(title='Hidden', project_id=other.id)
    option = Component(project_id=seed_project.id, name='Module') if kind == 'components' else ProjectVersion(project_id=seed_project.id, name='v1')
    db_session.add_all([own_item, hidden, option])
    await db_session.flush()
    field = 'component_id' if kind == 'components' else 'version_id'
    payload = {field: str(option.id)}
    if kind == 'versions': payload['version_type'] = 'fix'
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app_client), base_url='http://test') as client:
        read = await client.get(f'/api/v1/{kind}/work-items/{hidden.id}')
        assert read.status_code == 403
        added = await client.post(f'/api/v1/{kind}/work-items/{hidden.id}', json=payload)
        assert added.status_code == 403
        missing = await client.post(f'/api/v1/{kind}/work-items/{uuid.uuid4()}', json=payload)
        assert missing.status_code == 404
        allowed = await client.post(f'/api/v1/{kind}/work-items/{own_item.id}', json=payload)
        assert allowed.status_code == 201
        denied_delete = await client.delete(f'/api/v1/{kind}/work-items/{hidden.id}/{option.id}')
        assert denied_delete.status_code == 403
        foreign_option = Component(project_id=other.id, name='Foreign') if kind == 'components' else ProjectVersion(project_id=other.id, name='foreign')
        db_session.add(foreign_option)
        await db_session.flush()
        cross = await client.post(f'/api/v1/{kind}/work-items/{own_item.id}', json={**payload, field: str(foreign_option.id)})
        assert cross.status_code == 422
