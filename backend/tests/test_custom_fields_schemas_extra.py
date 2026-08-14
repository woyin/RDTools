"""Extra custom-fields schema test: invalid JSON string survives validator."""

import pytest
from pydantic import ValidationError

from app.custom_fields.schemas import CustomFieldResponse


def test_json_dict_validator_returns_raw_string_for_invalid_json():
    # options is a JSON-annotated dict field; an unparseable string is
    # returned as-is by the BeforeValidator and then fails dict validation.
    with pytest.raises(ValidationError):
        CustomFieldResponse(
            id="00000000-0000-0000-0000-000000000000",
            project_id="00000000-0000-0000-0000-000000000000",
            name="f",
            field_key="f",
            field_type="text",
            options="{invalid json",
            required=False,
            sort_order=0,
            created_at="2024-01-01T00:00:00",
            updated_at="2024-01-01T00:00:00",
        )
