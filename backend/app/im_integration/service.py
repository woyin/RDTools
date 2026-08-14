"""IM integration service — Feishu / DingTalk / Slack."""

from __future__ import annotations

import re

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.im_integration.schemas import IMCommand, IMNotification
from app.models.integration import IntegrationType

from app.core.observability.logging import get_logger
from app.core.outbound_http import validate_outbound_url

logger = get_logger("app.im_integration")

_COMMAND_PATTERN = re.compile(r"^/(\w+)(?:\s+(.+))?$")


class IMIntegrationService:
    @staticmethod
    def parse_im_command(text: str | None) -> IMCommand | None:
        """Parse IM slash commands: /bug, /task, /status, /my."""
        if not text:
            return None
        text = text.strip()
        match = _COMMAND_PATTERN.match(text)
        if not match:
            return None
        command = match.group(1).lower()
        description = match.group(2) or ""
        if command not in ("bug", "task", "status", "my"):
            return None
        work_item_number = None
        number_match = re.search(r"RD-(\d+)", description, re.IGNORECASE)
        if number_match:
            work_item_number = f"RD-{number_match.group(1)}"
        return IMCommand(
            command=command,
            description=description,
            work_item_number=work_item_number,
        )

    @staticmethod
    async def send_im_notification(
        integration_type: str,
        config: dict,
        notification: IMNotification,
    ) -> bool:
        """Send notification to IM platform via webhook."""
        webhook_url = config.get("webhook_url", "")
        if not webhook_url:
            logger.warning("No webhook_url configured for IM integration")
            return False

        try:
            await validate_outbound_url(webhook_url)
            if integration_type == IntegrationType.feishu.value:
                return await IMIntegrationService._send_feishu(
                    webhook_url, notification
                )
            elif integration_type == IntegrationType.dingtalk.value:
                return await IMIntegrationService._send_dingtalk(
                    webhook_url, notification, config
                )
            elif integration_type == IntegrationType.slack.value:
                return await IMIntegrationService._send_slack(
                    webhook_url, notification
                )
            else:
                logger.warning("Unsupported IM type: %s", integration_type)
                return False
        except Exception as exc:
            logger.error("Failed to send IM notification: %s", exc)
            return False

    @staticmethod
    async def _send_feishu(webhook_url: str, notification: IMNotification) -> bool:
        """Send Feishu interactive card message."""
        payload = {
            "msg_type": "interactive",
            "card": {
                "header": {
                    "title": {"tag": "plain_text", "content": notification.title},
                },
                "elements": [
                    {
                        "tag": "markdown",
                        "content": notification.message,
                    }
                ],
            },
        }
        if notification.url:
            payload["card"]["elements"].append(
                {
                    "tag": "action",
                    "actions": [
                        {
                            "tag": "button",
                            "text": {"tag": "plain_text", "content": "查看详情"},
                            "url": notification.url,
                            "type": "primary",
                        }
                    ],
                }
            )
        if notification.mentions:
            mention_text = " ".join(f"<at user_id={m}>{m}</at>" for m in notification.mentions)
            payload["card"]["elements"].append(
                {"tag": "markdown", "content": mention_text}
            )

        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
            resp = await client.post(webhook_url, json=payload)
            return resp.status_code == 200

    @staticmethod
    async def _send_dingtalk(
        webhook_url: str, notification: IMNotification, config: dict
    ) -> bool:
        """Send DingTalk markdown message."""
        payload = {
            "msgtype": "markdown",
            "markdown": {
                "title": notification.title,
                "text": f"### {notification.title}\n\n{notification.message}",
            },
        }
        if notification.url:
            payload["markdown"]["text"] += f"\n\n[查看详情]({notification.url})"

        # DingTalk may require a sign parameter
        secret = config.get("secret")
        if secret:
            import hashlib
            import time
            import urllib.parse

            timestamp = str(int(time.time() * 1000))
            string_to_sign = f"{timestamp}\n{secret}"
            hmac_code = hashlib.sha256(
                string_to_sign.encode("utf-8")
            ).hexdigest()
            sign = urllib.parse.quote_plus(hmac_code)
            webhook_url = f"{webhook_url}&timestamp={timestamp}&sign={sign}"

        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
            resp = await client.post(webhook_url, json=payload)
            return resp.status_code == 200

    @staticmethod
    async def _send_slack(webhook_url: str, notification: IMNotification) -> bool:
        """Send Slack block kit message."""
        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": notification.title},
            },
            {"type": "section", "text": {"type": "mrkdwn", "text": notification.message}},
        ]
        if notification.url:
            blocks.append(
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "查看详情"},
                            "url": notification.url,
                        }
                    ],
                }
            )
        payload = {"blocks": blocks}
        if notification.mentions:
            blocks.append(
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": " ".join(f"<@{m}>" for m in notification.mentions),
                    },
                }
            )

        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
            resp = await client.post(webhook_url, json=payload)
            return resp.status_code == 200

    @staticmethod
    def _extract_feishu_text(payload: dict) -> str | None:
        event = payload.get("event", {})
        message = event.get("message", {})
        content = message.get("content", "")
        if message.get("message_type", "") != "text":
            return content
        import json
        try:
            return json.loads(content).get("text", "")
        except (json.JSONDecodeError, TypeError):
            return content

    @staticmethod
    def _extract_dingtalk_text(payload: dict) -> str | None:
        if payload.get("msgtype", "") == "text":
            return payload.get("text", {}).get("content", "")
        return payload.get("content", "")

    @staticmethod
    def _extract_slack_text(payload: dict) -> str | None:
        event = payload.get("event", {})
        texts: list[str] = []
        for block in event.get("blocks", []):
            for element in block.get("elements", []):
                if "text" in element:
                    texts.append(element["text"].get("text", ""))
                else:
                    for sub in element.get("elements", []):
                        if "text" in sub:
                            texts.append(sub["text"].get("text", ""))
        return " ".join(texts) if texts else event.get("text", "")

    @classmethod
    def _extract_message_text(cls, payload: dict, platform: str) -> str | None:
        """Extract text content from platform-specific IM payload formats."""
        handlers = {
            IntegrationType.feishu.value: cls._extract_feishu_text,
            IntegrationType.dingtalk.value: cls._extract_dingtalk_text,
            IntegrationType.slack.value: cls._extract_slack_text,
        }
        handler = handlers.get(platform)
        return handler(payload) if handler else None
