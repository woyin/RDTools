"""IM integration service tests."""

import pytest

from app.im_integration.schemas import IMCommand
from app.im_integration.service import IMIntegrationService


@pytest.fixture
def im_service():
    return IMIntegrationService()


def test_parse_im_command_bug(im_service):
    result = im_service.parse_im_command("/bug login page crashes")
    assert result is not None
    assert result.command == "bug"
    assert result.description == "login page crashes"


def test_parse_im_command_task_with_rd_number(im_service):
    result = im_service.parse_im_command("/task implement feature RD-99")
    assert result is not None
    assert result.command == "task"
    assert result.work_item_number == "RD-99"


def test_parse_im_command_status(im_service):
    result = im_service.parse_im_command("/status")
    assert result is not None
    assert result.command == "status"


def test_parse_im_command_my(im_service):
    result = im_service.parse_im_command("/my")
    assert result is not None
    assert result.command == "my"


def test_parse_im_command_unknown(im_service):
    result = im_service.parse_im_command("/unknown command")
    assert result is None


def test_parse_im_command_no_slash(im_service):
    result = im_service.parse_im_command("just a regular message")
    assert result is None


def test_parse_im_command_none(im_service):
    result = im_service.parse_im_command(None)
    assert result is None


def test_extract_message_text_feishu(im_service):
    import json

    payload = {
        "event": {
            "message": {
                "message_type": "text",
                "content": json.dumps({"text": "/bug something"}),
            }
        }
    }
    result = im_service._extract_message_text(payload, "feishu")
    assert result == "/bug something"


def test_extract_message_text_dingtalk(im_service):
    payload = {
        "msgtype": "text",
        "text": {"content": "/task do something"},
    }
    result = im_service._extract_message_text(payload, "dingtalk")
    assert result == "/task do something"


def test_extract_message_text_slack(im_service):
    payload = {
        "event": {
            "text": "/status",
            "blocks": [],
        }
    }
    result = im_service._extract_message_text(payload, "slack")
    assert result == "/status"


def test_extract_message_text_slack_blocks(im_service):
    payload = {
        "event": {
            "blocks": [
                {
                    "elements": [
                        {"text": {"text": "/my tasks"}}
                    ]
                }
            ]
        }
    }
    result = im_service._extract_message_text(payload, "slack")
    assert "/my tasks" in result


def test_extract_message_text_unknown_platform(im_service):
    result = im_service._extract_message_text({}, "unknown")
    assert result is None
