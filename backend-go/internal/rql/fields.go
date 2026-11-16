// Package rql implements the RDTools Query Language: lexer, parser and a
// compiler that emits parameterised SQL.
package rql

// Fields mirrors search/rql/fields.py in the Python reference.
var Fields = []string{
	"project",
	"key",
	"type",
	"status",
	"statusCategory",
	"priority",
	"assignee",
	"reporter",
	"labels",
	"component",
	"sprint",
	"parent",
	"epic",
	"resolution",
	"storyPoints",
	"requirementKind",
	"created",
	"updated",
	"due",
	"text",
}

// SortableFields are the ORDER BY targets that have a meaningful total order.
var SortableFields = []string{
	"key",
	"type",
	"status",
	"priority",
	"resolution",
	"storyPoints",
	"requirementKind",
	"created",
	"updated",
	"due",
}

// StatusCategories is the derived status → category mapping.
var StatusCategories = map[string][]string{
	"todo":        {"needs_triage", "needs_review", "ready_for_planning"},
	"in_progress": {"in_progress", "needs_validation"},
	"done":        {"done", "closed"},
}

// SuggestValues are the static value suggestions per field.
var SuggestValues = map[string][]string{
	"type": {
		"requirement", "epic", "story", "subtask", "bug", "change", "task", "idea",
		"decision_follow_up", "technical_debt",
	},
	"status": {
		"needs_triage", "needs_review", "ready_for_planning", "in_progress",
		"needs_validation", "done", "closed",
	},
	"statusCategory":  {"todo", "in_progress", "done"},
	"priority":        {"critical", "high", "medium", "low"},
	"resolution":      {"done", "wont_do", "duplicate"},
	"requirementKind": {"functional", "non_functional"},
}

// Functions are the RQL function names offered by the suggest endpoint.
var Functions = []string{
	"currentUser()",
	"openSprints()",
	"closedSprints()",
	"now()",
	"startOfDay()",
	"startOfDay(-7d)",
	"startOfWeek()",
}

func fieldSet() map[string]bool {
	set := make(map[string]bool, len(Fields))
	for _, field := range Fields {
		set[field] = true
	}
	return set
}
