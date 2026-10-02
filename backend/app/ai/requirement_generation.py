"""Shared requirement candidate construction; formal adoption stays in its writer."""
from __future__ import annotations

from copy import deepcopy

from app.work_items.hierarchy import allowed_direct_child_types


def construct_children(output: dict, parent_type: str) -> dict:
    allowed = allowed_direct_child_types(parent_type)
    rows = output.get('items')
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        return output  # The owning draft schema rejects malformed output.
    candidate = deepcopy(output)
    changes = []
    if len(allowed) == 1:
        forced = next(iter(allowed))
        for row in candidate['items']:
            if row.get('type') != forced:
                changes.append({'id': row.get('id'), 'field': 'type', 'model_value': row.get('type'), 'program_value': forced, 'source': 'work_item_hierarchy'})
            row['type'] = forced
    if changes:
        candidate['_generation'] = {**candidate.get('_generation', {}), 'original_candidate': deepcopy(output), 'program_assignments': changes}
    return candidate
