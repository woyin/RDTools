"""Extra custom-fields router tests: malformed JSON columns, update branches, value upsert."""

import json
import uuid

import httpx
import pytest

from app.models.custom_field import CustomField, CustomFieldValue


def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_field_with_malformed_options_json_returns_none(db_session, app_client, seed_project):
    field = CustomField(
        project_id=seed_project.id,
        name="Broken Options",
        field_key="broken_opts",
        field_type="select",
        options="{not valid json",
    )
    db_session.add(field)
    await db_session.flush()

    async with _client(app_client) as c:
        r = await c.get(
            "/api/v1/custom-fields/", params={"project_id": str(seed_project.id)}
        )
        assert r.status_code == 200
        rows = [row for row in r.json() if row["id"] == str(field.id)]
        assert rows and rows[0]["options"] is None


@pytest.mark.asyncio
async def test_value_with_malformed_value_json_returns_none(db_session, app_client, seed_project):
    field = CustomField(
        project_id=seed_project.id,
        name="Json Field",
        field_key="json_field",
        field_type="text",
    )
    db_session.add(field)
    await db_session.flush()
    work_item_id = uuid.uuid4()
    value = CustomFieldValue(
        work_item_id=work_item_id,
        field_id=field.id,
        value_json="{broken",
    )
    db_session.add(value)
    await db_session.flush()

    async with _client(app_client) as c:
        r = await c.get(f"/api/v1/custom-fields/work-items/{work_item_id}/values")
        assert r.status_code == 200
        assert r.json()[0]["value_json"] is None


@pytest.mark.asyncio
async def test_update_field_type_and_options_branches(db_session, app_client, seed_project):
    async with _client(app_client) as c:
        r = await c.post(
            "/api/v1/custom-fields/",
            json={
                "project_id": str(seed_project.id),
                "name": "Mutable",
                "field_key": "mutable",
                "field_type": "text",
            },
        )
        assert r.status_code == 201, r.text
        field_id = r.json()["id"]

        r = await c.put(
            f"/api/v1/custom-fields/{field_id}",
            json={"field_type": "number", "options": {"min": 0, "max": 10}},
        )
        assert r.status_code == 200, r.text
        assert r.json()["field_type"] == "number"
        assert r.json()["options"] == {"min": 0, "max": 10}


@pytest.mark.asyncio
async def test_upsert_values_updates_existing_row(db_session, app_client, seed_project):
    work_item_id = uuid.uuid4()
    async with _client(app_client) as c:
        r = await c.post(
            "/api/v1/custom-fields/",
            json={
                "project_id": str(seed_project.id),
                "name": "Upsert Field",
                "field_key": "upsert_field",
                "field_type": "text",
            },
        )
        field_id = r.json()["id"]

        # Initial insert
        r = await c.post(
            f"/api/v1/custom-fields/work-items/{work_item_id}/values",
            json=[{"field_id": field_id, "value_text": "v1"}],
        )
        assert r.status_code == 201, r.text

        # Second call hits the update branch for every column type
        r = await c.post(
            f"/api/v1/custom-fields/work-items/{work_item_id}/values",
            json=[
                {
                    "field_id": field_id,
                    "value_text": "v2",
                    "value_number": 3.5,
                    "value_date": "2024-05-01",
                    "value_json": {"nested": True},
                }
            ],
        )
        assert r.status_code == 201, r.text
        row = r.json()[0]
        assert row["value_text"] == "v2"
        assert row["value_number"] == 3.5
        assert row["value_date"] == "2024-05-01"
        assert row["value_json"] == {"nested": True}

        # Verify persisted
        r = await c.get(f"/api/v1/custom-fields/work-items/{work_item_id}/values")
        assert r.status_code == 200
        assert len(r.json()) == 1
        assert r.json()[0]["value_text"] == "v2"
