"""Unit tests for pure project use-case helpers.

Covers key derivation (``derive_key_base``) and the status-transition guard
(``validate_status_transition``) directly, without an HTTP round-trip.
"""

import pytest
from fastapi import HTTPException

from app.models.project import Project, ProjectStatus
from app.projects.service import derive_key_base, validate_status_transition


class TestDeriveKeyBase:
    def test_multi_token_name_uses_initials(self):
        assert derive_key_base("Supply Chain Management") == "SCM"

    def test_single_token_uses_first_letter(self):
        assert derive_key_base("RDTools") == "R"

    def test_mixed_separators_are_normalized(self):
        assert derive_key_base("supply-chain_management/release") == "SCMR"

    def test_caps_at_four_characters(self):
        assert derive_key_base("Alpha Beta Gamma Delta Epsilon") == "ABGD"

    def test_lowercase_is_uppercased(self):
        assert derive_key_base("rd tools") == "RT"

    def test_empty_name_falls_back_to_prj(self):
        assert derive_key_base("") == "PRJ"

    def test_whitespace_only_falls_back_to_prj(self):
        assert derive_key_base("   ") == "PRJ"

    def test_separators_only_falls_back_to_prj(self):
        assert derive_key_base("---_/") == "PRJ"


class TestValidateStatusTransition:
    def test_allowed_transition_passes(self):
        project = Project(status=ProjectStatus.planning.value)
        # planning -> active is allowed (no exception raised)
        validate_status_transition(project, ProjectStatus.active.value)

    def test_same_status_passes_when_listed(self):
        project = Project(status=ProjectStatus.active.value)
        validate_status_transition(project, ProjectStatus.active.value)

    def test_disallowed_transition_raises_400(self):
        project = Project(status=ProjectStatus.completed.value)
        with pytest.raises(HTTPException) as exc_info:
            validate_status_transition(project, ProjectStatus.archived.value)
        assert exc_info.value.status_code == 400
        assert "不允许的状态流转" in exc_info.value.detail
        assert "completed" in exc_info.value.detail

    def test_unknown_source_status_has_no_allowed_transitions(self):
        project = Project(status="nonexistent-status")
        with pytest.raises(HTTPException) as exc_info:
            validate_status_transition(project, ProjectStatus.active.value)
        assert exc_info.value.status_code == 400
