"""Tests for P12: Git/CI Webhook verification and deduplication."""

import httpx
import pytest

from app.models.integration import Integration, IntegrationType


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_webhook_deduplication_by_delivery_id(db_session, app_client, seed_project):
    """P12: Duplicate webhook delivery with same X-GitHub-Delivery returns 200 replayed."""
    integration = Integration(
        project_id=seed_project.id,
        integration_type=IntegrationType.github.value,
        name="GitHub Integration",
        config="{}",
        webhook_token="secret-token-123",
        enabled=True,
    )
    db_session.add(integration)
    await db_session.flush()

    headers = {
        "x-github-delivery": "delivery-uuid-999",
        "x-github-event": "push",
    }
    payload = {
        "ref": "refs/heads/main",
        "commits": [],
    }

    async with await _client(app_client) as c:
        # First delivery: processed
        r1 = await c.post(
            f"/api/v1/integrations/webhooks/{integration.id}/secret-token-123",
            headers=headers,
            json=payload,
        )
        assert r1.status_code == 200
        assert r1.json().get("duplicated") is not True

        # Second delivery: deduplicated
        r2 = await c.post(
            f"/api/v1/integrations/webhooks/{integration.id}/secret-token-123",
            headers=headers,
            json=payload,
        )
        assert r2.status_code == 200
        data2 = r2.json()
        assert data2.get("duplicated") is True
        assert data2.get("replayed") is True


@pytest.mark.asyncio
async def test_webhook_invalid_token_rejected(db_session, app_client, seed_project):
    """P12: Invalid token is strictly rejected with 403."""
    integration = Integration(
        project_id=seed_project.id,
        integration_type=IntegrationType.github.value,
        name="GitHub Repo",
        config="{}",
        webhook_token="real-token-456",
        enabled=True,
    )
    db_session.add(integration)
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/integrations/webhooks/{integration.id}/wrong-token",
            json={"action": "opened"},
        )
        assert r.status_code == 403
