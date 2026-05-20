"""Core module tests: security (token), types, config, work_items service."""

import uuid

import pytest

from app.core.config import Settings, get_settings
from app.core.security import create_access_token, verify_token
from app.core.types import GUID
from app.models.work_item import WorkItemStatus
from app.work_items.service import (
    ALLOWED_TRANSITIONS,
    ensure_status_transition,
    suggestion_to_json_text,
)


# ---------------------------------------------------------------------------
# Security
# ---------------------------------------------------------------------------

class TestSecurity:
    def test_create_and_verify_token(self):
        token = create_access_token(data={"sub": str(uuid.uuid4())})
        token_data = verify_token(token)
        assert token_data.sub is not None

    def test_verify_token_rejects_invalid(self):
        with pytest.raises(Exception):
            verify_token("invalid-token")

    def test_verify_password_module_importable(self):
        from app.core.security import verify_password, get_password_hash
        assert callable(verify_password)
        assert callable(get_password_hash)


# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------

class TestGUID:
    def test_guid_roundtrip_with_uuid(self):
        guid = GUID()
        value = uuid.uuid4()

        class FakeDialect:
            name = "sqlite"

        bound = guid.process_bind_param(value, FakeDialect())
        assert isinstance(bound, str)
        assert len(bound) == 32

        result = guid.process_result_value(bound, FakeDialect())
        assert result == value

    def test_guid_none(self):
        guid = GUID()

        class FakeDialect:
            name = "sqlite"

        assert guid.process_bind_param(None, FakeDialect()) is None
        assert guid.process_result_value(None, FakeDialect()) is None


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

class TestConfig:
    def test_default_settings_load(self):
        settings = get_settings()
        assert settings.app.name == "RDTools"
        assert settings.database.url
        assert settings.auth.jwt_secret

    def test_settings_from_yaml(self):
        settings = Settings.from_yaml()
        assert settings.app.version


# ---------------------------------------------------------------------------
# Work item service
# ---------------------------------------------------------------------------

class TestWorkItemService:
    def test_suggestion_to_json_text_dict(self):
        result = suggestion_to_json_text({"title": "test"})
        assert '"title"' in result

    def test_suggestion_to_json_text_string(self):
        result = suggestion_to_json_text("raw string")
        assert result == "raw string"

    def test_closed_status_has_no_outgoing_transitions(self):
        assert ALLOWED_TRANSITIONS[WorkItemStatus.closed.value] == set()

    def test_same_status_transition_is_allowed(self):
        ensure_status_transition("needs_triage", "needs_triage")
