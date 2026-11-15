package store

import (
	"errors"
	"testing"
	"time"
)

func TestAllowedDirectChildTypesMatchesPython(t *testing.T) {
	epic := allowedDirectChildTypes("epic")
	if epic["epic"] || epic["subtask"] {
		t.Fatalf("epic parents must reject epic and subtask children: %+v", epic)
	}
	for _, wanted := range []string{"requirement", "story", "task", "bug"} {
		if !epic[wanted] {
			t.Fatalf("epic parents must accept %s", wanted)
		}
	}
	if len(allowedDirectChildTypes("subtask")) != 0 {
		t.Fatal("subtask parents must have no allowed children")
	}
	story := allowedDirectChildTypes("story")
	if len(story) != 1 || !story["subtask"] {
		t.Fatalf("non-epic parents accept only subtasks: %+v", story)
	}
}

func TestTruncateRunesKeepsLabelLimits(t *testing.T) {
	if got := truncateRunes("alpha", 100); got != "alpha" {
		t.Fatalf("short value changed: %q", got)
	}
	long := make([]rune, 0, 120)
	for i := 0; i < 120; i++ {
		long = append(long, 'ä')
	}
	if got := truncateRunes(string(long), 100); len([]rune(got)) != 100 {
		t.Fatalf("expected 100 runes, got %d", len([]rune(got)))
	}
}

func TestEnsureEffectiveDateRangeUsesEffectiveValues(t *testing.T) {
	start := time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
	due := time.Date(2026, 2, 1, 0, 0, 0, 0, time.UTC)
	item := WorkItem{StartDate: &start, DueDate: &due}

	if err := ensureEffectiveDateRange(item, map[string]any{}); err != nil {
		t.Fatalf("unchanged window rejected: %v", err)
	}
	later := time.Date(2026, 3, 1, 0, 0, 0, 0, time.UTC)
	if err := ensureEffectiveDateRange(item, map[string]any{"start_date": later}); err == nil {
		t.Fatal("expected a start after due to be rejected")
	} else {
		var rule RuleError
		if !errors.As(err, &rule) || rule.Status != 422 {
			t.Fatalf("expected a 422 rule error, got %v", err)
		}
	}
	if err := ensureEffectiveDateRange(item, map[string]any{"due_date": nil}); err != nil {
		t.Fatalf("clearing the due date must pass: %v", err)
	}
}

func TestSameJSONComparesColumns(t *testing.T) {
	if !sameJSON([]byte("[]"), "[]") {
		t.Fatal("identical JSON must compare equal")
	}
	if sameJSON([]byte("[]"), "[1]") {
		t.Fatal("different JSON must compare unequal")
	}
	if sameJSON([]byte("[]"), nil) {
		t.Fatal("a non-JSON value must compare unequal")
	}
}

func TestFieldPtrAndEffectiveField(t *testing.T) {
	if fieldPtr(nil) != nil {
		t.Fatal("nil must stay nil")
	}
	value := fieldPtr("abc")
	if value == nil || *value != "abc" {
		t.Fatalf("string not returned: %v", value)
	}
	fallback := "fallback"
	if got := effectiveField(map[string]any{}, "parent_id", &fallback); got == nil || *got != "fallback" {
		t.Fatalf("fallback not used: %v", got)
	}
	if got := effectiveField(map[string]any{"parent_id": nil}, "parent_id", &fallback); got != nil {
		t.Fatalf("explicit null must win: %v", got)
	}
}
