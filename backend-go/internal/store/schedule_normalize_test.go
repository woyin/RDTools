package store

// The verified-plan normalisation is pure, so these tests need no database.

import (
	"strings"
	"testing"
)

func normalizeFixture() ScheduleInputs {
	points := 3.0
	five := 5.0
	return ScheduleInputs{
		Candidates: []ScheduleCandidate{
			{ID: "a", Title: "甲事项", Status: "ready_for_planning", Type: "feature", Priority: "high", Revision: 2, StoryPoints: &points},
			{ID: "b", Title: "乙事项", Status: "ready_for_planning", Type: "task", Priority: "medium", Revision: 1, StoryPoints: &five, BlockedBy: []ScheduleBlocker{
				{ID: "a", Title: "甲事项", Status: "ready_for_planning", StoryPoints: &points},
			}},
		},
		Executors: []ScheduleExecutor{
			{ID: "u1", Name: "张三", Username: "zhangsan", Kind: "human"},
			{ID: "u2", Name: "审批 Agent", Username: "reviewer-agent", Kind: "agent"},
		},
	}
}

func planWarnings(plan map[string]any) []string {
	raw, _ := plan["warnings"].([]any)
	warnings := make([]string, 0, len(raw))
	for _, value := range raw {
		warnings = append(warnings, value.(string))
	}
	return warnings
}

func hasWarning(warnings []string, fragment string) bool {
	for _, warning := range warnings {
		if strings.Contains(warning, fragment) {
			return true
		}
	}
	return false
}

func assignmentItemIDs(plan map[string]any) []string {
	rows, _ := plan["assignments"].([]any)
	ids := make([]string, 0, len(rows))
	for _, value := range rows {
		ids = append(ids, value.(map[string]any)["item_id"].(string))
	}
	return ids
}

// TestNormalizeScheduleSuggestionFlagsUnverifiableEntries proves an unknown or
// repeated item is reported for correction while the rest of the plan survives.
func TestNormalizeScheduleSuggestionFlagsUnverifiableEntries(t *testing.T) {
	plan := normalizeScheduleSuggestion(map[string]any{
		"assignments": []any{
			map[string]any{"item_id": "a", "reason": "容量允许"},
			map[string]any{"item_id": "missing"},
			map[string]any{"item_id": "a"},
			"not-an-object",
		},
		"warnings": []any{"保留模型提示"},
	}, normalizeFixture())

	if got := assignmentItemIDs(plan); len(got) != 1 || got[0] != "a" {
		t.Fatalf("only the verifiable entry may survive, got %v", got)
	}
	correction, _ := plan["needs_correction"].([]any)
	if len(correction) != 3 || correction[0] != 1 || correction[1] != 2 || correction[2] != 3 {
		t.Fatalf("unexpected needs_correction: %v", correction)
	}
	entry := plan["assignments"].([]any)[0].(map[string]any)
	if entry["title"] != "甲事项" || entry["item_type"] != "feature" {
		t.Fatalf("the reference fields must be filled from the candidate, got %v", entry)
	}
	if entry["reason"] != "容量允许" {
		t.Fatalf("model fields must be preserved, got %v", entry)
	}
	if !hasWarning(planWarnings(plan), "保留模型提示") {
		t.Fatalf("the model warnings must be kept, got %v", planWarnings(plan))
	}
}

// TestNormalizeScheduleSuggestionResolvesExecutor proves executor ids and names
// are resolved inside the reviewed set and unknown ones are flagged.
func TestNormalizeScheduleSuggestionResolvesExecutor(t *testing.T) {
	plan := normalizeScheduleSuggestion(map[string]any{
		"assignments": []any{
			map[string]any{"item_id": "a", "assignee_id": "u2"},
			map[string]any{"item_id": "b", "assignee": "张三"},
		},
	}, normalizeFixture())
	rows := plan["assignments"].([]any)
	byID := map[string]map[string]any{}
	for _, value := range rows {
		entry := value.(map[string]any)
		byID[entry["item_id"].(string)] = entry
	}
	if byID["a"]["assignee_id"] != "u2" || byID["a"]["assignee_kind"] != "agent" {
		t.Fatalf("the executor id must resolve, got %v", byID["a"])
	}
	if byID["b"]["assignee_id"] != "u1" || byID["b"]["assignee_name"] != "张三" {
		t.Fatalf("a member name must resolve, got %v", byID["b"])
	}

	flagged := normalizeScheduleSuggestion(map[string]any{
		"assignments": []any{map[string]any{"item_id": "a", "assignee_id": "outsider"}},
	}, normalizeFixture())
	entry := flagged["assignments"].([]any)[0].(map[string]any)
	if entry["assignee_id"] != nil || entry["assignee_name"] != nil {
		t.Fatalf("an unknown executor must be cleared, got %v", entry)
	}
	if !hasWarning(planWarnings(flagged), "执行者建议不属于当前项目成员") {
		t.Fatalf("the executor warning is missing: %v", planWarnings(flagged))
	}
}

// TestNormalizeScheduleSuggestionOrdersBlockers proves the emitted order and
// the blocker warnings follow the candidate dependencies.
func TestNormalizeScheduleSuggestionOrdersBlockers(t *testing.T) {
	plan := normalizeScheduleSuggestion(map[string]any{
		"assignments": []any{
			map[string]any{"item_id": "b"},
			map[string]any{"item_id": "a"},
		},
	}, normalizeFixture())
	if got := assignmentItemIDs(plan); len(got) != 2 || got[0] != "a" || got[1] != "b" {
		t.Fatalf("the blocker must come first, got %v", got)
	}
	if !hasWarning(planWarnings(plan), "已按阻塞关系调整了建议顺序") {
		t.Fatalf("the reorder warning is missing: %v", planWarnings(plan))
	}

	// A cycle cannot be ordered: the input order is kept and reported.
	cyclic := normalizeFixture()
	cyclic.Candidates[0].BlockedBy = []ScheduleBlocker{{ID: "b", Title: "乙事项", Status: "ready_for_planning"}}
	cyclePlan := normalizeScheduleSuggestion(map[string]any{
		"assignments": []any{
			map[string]any{"item_id": "a"},
			map[string]any{"item_id": "b"},
		},
	}, cyclic)
	if !hasWarning(planWarnings(cyclePlan), "循环依赖") {
		t.Fatalf("the cycle warning is missing: %v", planWarnings(cyclePlan))
	}

	// A blocker outside the suggestion is reported per planned item.
	outside := normalizeFixture()
	outside.Candidates[0].BlockedBy = []ScheduleBlocker{{ID: "z", Title: "外部事项", Status: "in_progress"}}
	outsidePlan := normalizeScheduleSuggestion(map[string]any{
		"assignments": []any{map[string]any{"item_id": "a"}},
	}, outside)
	if !hasWarning(planWarnings(outsidePlan), "仍被未排入本建议的事项阻塞") {
		t.Fatalf("the outside-blocker warning is missing: %v", planWarnings(outsidePlan))
	}
}

// TestNormalizeScheduleSuggestionValidatesCapacity proves the reported totals
// and the capacity warnings are computed, never placeholders.
func TestNormalizeScheduleSuggestionValidatesCapacity(t *testing.T) {
	inputs := normalizeFixture()
	inputs.Candidates[1].StoryPoints = nil

	capacity := 5.0
	inputs.CapacityPoints = &capacity
	plan := normalizeScheduleSuggestion(map[string]any{
		"assignments": []any{
			map[string]any{"item_id": "a"},
			map[string]any{"item_id": "b"},
		},
	}, inputs)
	validation, ok := plan["planning_validation"].(map[string]any)
	if !ok {
		t.Fatalf("planning_validation is missing: %v", plan)
	}
	if validation["capacity_story_points"] != &capacity {
		t.Fatalf("unexpected capacity: %v", validation["capacity_story_points"])
	}
	if validation["planned_story_points"] != 3.0 {
		t.Fatalf("unexpected planned points: %v", validation["planned_story_points"])
	}
	if validation["unknown_story_points_count"] != 1 {
		t.Fatalf("unexpected unknown count: %v", validation["unknown_story_points_count"])
	}
	if !hasWarning(planWarnings(plan), "未估故事点") {
		t.Fatalf("the unknown-points warning is missing: %v", planWarnings(plan))
	}

	lower := 2.0
	inputs.CapacityPoints = &lower
	over := normalizeScheduleSuggestion(map[string]any{
		"assignments": []any{map[string]any{"item_id": "a"}},
	}, inputs)
	if !hasWarning(planWarnings(over), "超过迭代容量") {
		t.Fatalf("the over-capacity warning is missing: %v", planWarnings(over))
	}

	inputs.CapacityPoints = nil
	unknown := normalizeScheduleSuggestion(map[string]any{
		"assignments": []any{map[string]any{"item_id": "a"}},
	}, inputs)
	if !hasWarning(planWarnings(unknown), "容量未知") {
		t.Fatalf("the unknown-capacity warning is missing: %v", planWarnings(unknown))
	}
	unknownValidation := unknown["planning_validation"].(map[string]any)
	// A missing capacity is a nil pointer, which serialises as JSON null.
	if value, ok := unknownValidation["capacity_story_points"].(*float64); !ok || value != nil {
		t.Fatalf("an unknown capacity must stay null: %v", unknownValidation)
	}
}
