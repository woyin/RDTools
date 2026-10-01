"""Frontend multipart CSV contract and project numbering regression."""
import json

import httpx
import pytest


@pytest.mark.asyncio
async def test_csv_frontend_form_assigns_contiguous_keys(app_client, seed_project):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app_client), base_url='http://test') as client:
        response = await client.post('/api/v1/import-export/csv/import',
            data={'request': json.dumps({'project_id': str(seed_project.id), 'column_mapping': {'title': 'title'}})},
            files={'file': ('items.csv', b'title\nFirst\n\nSecond\n', 'text/csv')})
        assert response.status_code == 200, response.text
        assert response.json()['created'] == 2
        for number in (1, 2):
            item = await client.get(f'/api/v1/work-items/by-key/{seed_project.key}-{number}')
            assert item.status_code == 200


@pytest.mark.asyncio
async def test_invalid_csv_form_reports_validation_error(app_client):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app_client), base_url='http://test') as client:
        response = await client.post('/api/v1/import-export/csv/import',
            data={'request': '{invalid'}, files={'file': ('items.csv', b'title\nFirst\n', 'text/csv')})
        assert response.status_code == 422
