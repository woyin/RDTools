"""Workflow template tests."""

from app.models.workflow import WorkflowEntityType
from app.workflows.router import WORKFLOW_TEMPLATES


def test_workflow_templates_cover_all_entity_types() -> None:
    assert set(WORKFLOW_TEMPLATES) == set(WorkflowEntityType)


def test_workflow_templates_have_required_transition_fields() -> None:
    for entity_type, transitions in WORKFLOW_TEMPLATES.items():
        assert transitions, f"{entity_type.value} should have at least one transition"
        for transition in transitions:
            assert transition["name"]
            assert transition["from_status"]
            assert transition["to_status"]
            assert transition["from_status"] != transition["to_status"]
