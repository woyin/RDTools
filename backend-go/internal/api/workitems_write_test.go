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
		{"title": json.RawMessage(`"x"`), "labels": json.RawMessage(`["a"]`)},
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

func TestUpdateInputRejectsStaleRevisionAndUnsupportedMoves(t *testing.T) {
	if _, err := buildUpdateInput(map[string]json.RawMessage{
		"expected_revision": json.RawMessage(`0`),
	}); err == nil {
		t.Fatal("expected expected_revision < 1 to be rejected")
	}
	if _, err := buildUpdateInput(map[string]json.RawMessage{
		"project_id": json.RawMessage(`"22222222-2222-4222-8222-222222222222"`),
	}); err == nil {
		t.Fatal("expected project moves to be rejected in S3")
	}
}

var _ = store.ErrRevisionConflict
