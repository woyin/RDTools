package api

import (
	"encoding/json"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestCreateInputAppliesPythonDefaults(t *testing.T) {
	raw := map[string]json.RawMessage{
		"title":      json.RawMessage(`"Parity created"`),
		"project_id": json.RawMessage(`"22222222-2222-4222-8222-222222222222"`),
	}
	input, err := buildCreateInput(raw)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if input.Type != "requirement" || input.Status != "needs_triage" || input.Priority != "medium" {
		t.Fatalf("defaults not applied: %+v", input)
	}
	if input.ProjectID == nil || *input.ProjectID != "22222222-2222-4222-8222-222222222222" {
		t.Fatalf("project id lost: %+v", input.ProjectID)
	}
	if string(input.Clarifications) != "[]" {
		t.Fatalf("clarification default must be an empty list, got %s", input.Clarifications)
	}
}

func TestCreateInputRejectsInvalidEnums(t *testing.T) {
	cases := []map[string]json.RawMessage{
		{"title": json.RawMessage(`"x"`), "type": json.RawMessage(`"nope"`)},
		{"title": json.RawMessage(`"x"`), "priority": json.RawMessage(`"urgent"`)},
		{"title": json.RawMessage(`"x"`), "resolution": json.RawMessage(`"nope"`)},
		{"title": json.RawMessage(`"x"`), "due_date": json.RawMessage(`"2026-13-01"`)},
		{"title": json.RawMessage(`"x"`), "story_points": json.RawMessage(`-1`)},
	}
	for _, raw := range cases {
		if _, err := buildCreateInput(raw); err == nil {
			t.Fatalf("expected a validation error for %v", raw)
		}
	}
	if _, err := buildCreateInput(map[string]json.RawMessage{}); err == nil {
		t.Fatal("expected a validation error for a missing title")
	}
}

func TestUpdateInputSeparatesFieldsStatusAndRevision(t *testing.T) {
	raw := map[string]json.RawMessage{
		"title":             json.RawMessage(`"Parity alpha v2"`),
		"description":       json.RawMessage(`null`),
		"status":            json.RawMessage(`"in_progress"`),
		"expected_revision": json.RawMessage(`2`),
	}
	input, err := buildUpdateInput(raw)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if input.Status == nil || *input.Status != "in_progress" {
		t.Fatalf("status not parsed: %+v", input.Status)
	}
	if input.ExpectedRevision == nil || *input.ExpectedRevision != 2 {
		t.Fatalf("expected_revision not parsed: %+v", input.ExpectedRevision)
	}
	if value, ok := input.Fields["title"]; !ok || value != "Parity alpha v2" {
		t.Fatalf("title field missing: %+v", input.Fields)
	}
	if value, ok := input.Fields["description"]; !ok || value != nil {
		t.Fatalf("null description must clear the column: %+v", input.Fields)
	}
}

func TestUpdateInputRejectsStaleRevision(t *testing.T) {
	if _, err := buildUpdateInput(map[string]json.RawMessage{
		"expected_revision": json.RawMessage(`0`),
	}); err == nil {
		t.Fatal("expected expected_revision < 1 to be rejected")
	}
}

func TestUpdateInputCarriesProjectMoves(t *testing.T) {
	input, err := buildUpdateInput(map[string]json.RawMessage{
		"project_id": json.RawMessage(`"88888888-8888-4888-8888-888888888888"`),
	})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if value, ok := input.Fields["project_id"]; !ok || value != "88888888-8888-4888-8888-888888888888" {
		t.Fatalf("project_id field missing: %+v", input.Fields)
	}
}

func TestUpdateInputDistinguishesLabelsAbsentEmptyAndNull(t *testing.T) {
	absent, err := buildUpdateInput(map[string]json.RawMessage{"title": json.RawMessage(`"x"`)})
	if err != nil || absent.Labels != nil {
		t.Fatalf("absent labels must stay nil: %+v (%v)", absent.Labels, err)
	}
	nullLabels, err := buildUpdateInput(map[string]json.RawMessage{"labels": json.RawMessage(`null`)})
	if err != nil || nullLabels.Labels != nil {
		t.Fatalf("null labels must stay nil: %+v (%v)", nullLabels.Labels, err)
	}
	empty, err := buildUpdateInput(map[string]json.RawMessage{"labels": json.RawMessage(`[]`)})
	if err != nil || empty.Labels == nil || len(*empty.Labels) != 0 {
		t.Fatalf("empty labels must clear the set: %+v (%v)", empty.Labels, err)
	}
	names, err := buildUpdateInput(map[string]json.RawMessage{"labels": json.RawMessage(`["Beta"," alpha ","beta"]`)})
	if err != nil || names.Labels == nil || len(*names.Labels) != 3 {
		t.Fatalf("labels not parsed: %+v (%v)", names.Labels, err)
	}
	if _, err := buildUpdateInput(map[string]json.RawMessage{"labels": json.RawMessage(`"nope"`)}); err == nil {
		t.Fatal("expected a non-list labels value to be rejected")
	}
}

func TestCreateInputParsesLabels(t *testing.T) {
	input, err := buildCreateInput(map[string]json.RawMessage{
		"title":  json.RawMessage(`"Parity created"`),
		"labels": json.RawMessage(`["Beta","alpha"]`),
	})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(input.Labels) != 2 || input.Labels[0] != "Beta" {
		t.Fatalf("labels not parsed: %+v", input.Labels)
	}
	if _, err := buildCreateInput(map[string]json.RawMessage{
		"title":  json.RawMessage(`"x"`),
		"labels": json.RawMessage(`{"a":1}`),
	}); err == nil {
		t.Fatal("expected a non-list labels value to be rejected")
	}
}

var _ = store.ErrRevisionConflict
