"""Integration management service."""

from __future__ import annotations

import json

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.integration import IntegrationEvent, IntegrationType

from app.core.observability.logging import get_logger
from app.core.outbound_http import validate_outbound_url

logger = get_logger("app.integrations")


class IntegrationService:
    @staticmethod
    async def test_connection(integration_type: IntegrationType, config: dict) -> dict:
        """Test connectivity to a third-party service without saving."""
        try:
            if integration_type in (IntegrationType.github, IntegrationType.gitlab):
                return await IntegrationService._test_git_connection(integration_type, config)
            elif integration_type in (IntegrationType.jenkins, IntegrationType.github_actions):
                return await IntegrationService._test_ci_connection(integration_type, config)
            elif integration_type in (
                IntegrationType.feishu,
                IntegrationType.dingtalk,
                IntegrationType.slack,
            ):
                return await IntegrationService._test_im_connection(integration_type, config)
            elif integration_type == IntegrationType.generic_webhook:
                return {"success": True, "message": "Generic webhook 无需连接测试"}
            else:
                return {"success": False, "message": f"不支持的集成类型: {integration_type.value}"}
        except Exception as exc:
            logger.warning("Integration test_connection failed: %s", exc)
            return {"success": False, "message": str(exc)}

    @staticmethod
    async def _test_git_connection(integration_type: IntegrationType, config: dict) -> dict:
        token = config.get("token", "")
        repo_url = config.get("repo_url", "")
        if not repo_url:
            return {"success": False, "message": "缺少 repo_url 配置"}
        if not token:
            return {"success": False, "message": "缺少 token 配置"}

        if integration_type == IntegrationType.github:
            headers = {
                "Authorization": f"token {token}",
                "Accept": "application/vnd.github.v3+json",
            }
            async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
                resp = await client.get("https://api.github.com/user", headers=headers)
                if resp.status_code == 200:
                    return {"success": True, "message": "GitHub 连接成功"}
                return {
                    "success": False,
                    "message": f"GitHub 认证失败: HTTP {resp.status_code}",
                }
        elif integration_type == IntegrationType.gitlab:
            headers = {"PRIVATE-TOKEN": token}
            base_url = config.get("base_url", "https://gitlab.com")
            await validate_outbound_url(base_url)
            async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
                resp = await client.get(f"{base_url.rstrip('/')}/api/v4/user", headers=headers)
                if resp.status_code == 200:
                    return {"success": True, "message": "GitLab 连接成功"}
                return {
                    "success": False,
                    "message": f"GitLab 认证失败: HTTP {resp.status_code}",
                }
        return {"success": False, "message": "未知 Git 集成类型"}

    @staticmethod
    async def _test_ci_connection(integration_type: IntegrationType, config: dict) -> dict:
        if integration_type == IntegrationType.jenkins:
            url = config.get("url", "")
            username = config.get("username", "")
            token = config.get("token", "")
            if not url:
                return {"success": False, "message": "缺少 Jenkins URL"}
            await validate_outbound_url(url)
            async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
                resp = await client.get(
                    f"{url.rstrip('/')}/api/json",
                    auth=(username, token),
                )
                if resp.status_code == 200:
                    return {"success": True, "message": "Jenkins 连接成功"}
                return {
                    "success": False,
                    "message": f"Jenkins 认证失败: HTTP {resp.status_code}",
                }
        elif integration_type == IntegrationType.github_actions:
            token = config.get("token", "")
            if not token:
                return {"success": False, "message": "缺少 GitHub token"}
            headers = {
                "Authorization": f"token {token}",
                "Accept": "application/vnd.github.v3+json",
            }
            async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
                resp = await client.get("https://api.github.com/user", headers=headers)
                if resp.status_code == 200:
                    return {"success": True, "message": "GitHub Actions 连接成功"}
                return {
                    "success": False,
                    "message": f"GitHub 认证失败: HTTP {resp.status_code}",
                }
        return {"success": False, "message": "未知 CI/CD 集成类型"}

    @staticmethod
    async def _test_im_connection(integration_type: IntegrationType, config: dict) -> dict:
        webhook_url = config.get("webhook_url", "")
        if not webhook_url:
            return {"success": False, "message": "缺少 webhook_url 配置"}
        await validate_outbound_url(webhook_url)
        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
            resp = await client.get(webhook_url)
            if resp.status_code < 400:
                return {"success": True, "message": f"{integration_type.value} 连接成功"}
            return {
                "success": False,
                "message": f"{integration_type.value} 连接失败: HTTP {resp.status_code}",
            }

    @staticmethod
    async def record_event(
        db: AsyncSession,
        integration_id,
        event_type: str,
        external_id: str | None = None,
        payload: dict | None = None,
    ) -> IntegrationEvent:
        """Record an integration event in the database."""
        event = IntegrationEvent(
            integration_id=integration_id,
            event_type=event_type,
            external_id=external_id,
            payload=json.dumps(payload) if payload else None,
            processed=False,
        )
        db.add(event)
        await db.flush()
        await db.refresh(event)
        return event

    @staticmethod
    async def process_webhook_delivery(
        db,
        integration,
        payload: dict,
        *,
        event_type: str | None = None,
        delivery_id: str | None = None,
    ) -> dict:
        """Apply one durably accepted delivery through the provider domain service."""
        from app.ci_integration.service import CIIntegrationService
        from app.git_integration.service import GitIntegrationService
        from app.im_integration.service import IMIntegrationService

        if integration.integration_type in (
            IntegrationType.github.value,
            IntegrationType.github_actions.value,
        ) and event_type in {"check_run", "workflow_run"}:
            if not delivery_id:
                raise ValueError("ci_delivery_id_required")
            handler = CIIntegrationService()
            result = await handler.handle_provider_check_event(
                db,
                integration,
                event_type=event_type,
                payload=payload,
                delivery_id=delivery_id,
            )
            return {"status": "ok", "result": result}

        if integration.integration_type in (
            IntegrationType.github.value,
            IntegrationType.gitlab.value,
        ):
            handler = GitIntegrationService()
            event_type = payload.get("object_kind", "")
            if "pull_request" in payload or event_type == "merge_request":
                if integration.integration_type == IntegrationType.github.value:
                    from app.delivery.verification import record_provider_pull_request_head

                    await record_provider_pull_request_head(
                        db,
                        integration=integration,
                        payload=payload,
                    )
                result = await handler.handle_pr_event(db, str(integration.id), payload)
            else:
                result = await handler.handle_push(db, str(integration.id), payload)
            return {"status": "ok", "result": result}

        if integration.integration_type in (
            IntegrationType.github_actions.value,
            IntegrationType.jenkins.value,
        ):
            handler = CIIntegrationService()
            if integration.integration_type == IntegrationType.github_actions.value:
                build_event = handler.parse_github_actions(payload)
            else:
                build_event = handler.parse_jenkins(payload)
            result = await handler.handle_build_event(db, str(integration.id), build_event)
            return {"status": "ok", "result": result}

        if integration.integration_type in (
            IntegrationType.feishu.value,
            IntegrationType.dingtalk.value,
            IntegrationType.slack.value,
        ):
            handler = IMIntegrationService()
            text = handler._extract_message_text(payload, integration.integration_type)
            command = handler.parse_im_command(text)
            if command:
                event = await IntegrationService.record_event(
                    db,
                    integration.id,
                    "im_command",
                    external_id=payload.get("event_id"),
                    payload=payload,
                )
                return {
                    "status": "ok",
                    "command": command.command,
                    "event_id": str(event.id),
                }
            await IntegrationService.record_event(
                db,
                integration.id,
                "im_message",
                external_id=payload.get("event_id"),
                payload=payload,
            )
            return {"status": "ok", "message": "消息已记录"}

        await IntegrationService.record_event(
            db,
            integration.id,
            "custom",
            external_id=payload.get("event_id"),
            payload=payload,
        )
        return {"status": "ok", "message": "事件已记录"}
