package migrate

import (
	"context"
	"fmt"
	"github.com/jackc/pgx/v5"
	"golang.org/x/text/cases"
	"golang.org/x/text/language"
	"strings"
)

func mergeRequirements(ctx context.Context, tx pgx.Tx) error {
	rows, e := records(ctx, tx, "SELECT * FROM requirements ORDER BY project_id,sort_order,created_at")
	if e != nil {
		return e
	}
	mapped, e := legacyMappings(ctx, tx, "requirement")
	if e != nil {
		return e
	}
	a, e := allocations(ctx, tx)
	if e != nil {
		return e
	}
	byID := map[string]record{}
	for _, r := range rows {
		byID[str(r["id"])] = r
	}
	kindOf := func(id string) (string, error) {
		r, e := records(ctx, tx, "SELECT requirement_kind FROM work_items WHERE id=$1", id)
		if e != nil {
			return "", e
		}
		if len(r) == 0 {
			return "", nil
		}
		return str(r[0]["requirement_kind"]), nil
	}
	epic := func(k string) bool { return k == "business" || k == "stakeholder" }
	for _, r := range rows {
		id := str(r["id"])
		if mapped[id] != "" {
			continue
		}
		kind := str(r["type"])
		if kind == "functional" {
			kind = "solution_functional"
		}
		if kind == "non_functional" {
			kind = "solution_non_functional"
		}
		parent, related := "", ""
		if r["parent_id"] != nil {
			original := mapped[str(r["parent_id"])]
			parent = original
			if parent != "" {
				k, e := kindOf(parent)
				if e != nil {
					return e
				}
				if !epic(k) {
					parent = ""
					cursor := str(r["parent_id"])
					seen := map[string]bool{}
					for cursor != "" && !seen[cursor] {
						seen[cursor] = true
						ancestor := byID[cursor]
						if ancestor == nil {
							break
						}
						if wi := mapped[cursor]; wi != "" {
							k, e := kindOf(wi)
							if e != nil {
								return e
							}
							if epic(k) {
								parent = wi
								break
							}
						}
						cursor = str(ancestor["parent_id"])
					}
					related = original
				}
			}
		}
		desc := r["description"]
		if truth(r["notes"]) {
			desc = section(desc, "备注", r["notes"])
		}
		if linked := str(r["work_item_id"]); linked != "" {
			old, e := records(ctx, tx, "SELECT * FROM work_items WHERE id=$1", linked)
			if e != nil {
				return e
			}
			if len(old) > 0 {
				v := old[0]
				u := record{"id": linked, "requirement_kind": kind, "business_value": r["business_value"], "value_outcome": r["value_outcome"], "value_metric": r["value_metric"], "stakeholder": r["stakeholder"]}
				for dst, src := range map[string]string{"title": "title", "priority": "priority", "acceptance_criteria": "acceptance_criteria", "owner_id": "assignee_id", "reporter_id": "reporter_id"} {
					if v[dst] == nil {
						u[dst] = r[src]
					}
				}
				switch {
				case truth(v["description"]) && truth(r["description"]) && v["description"] != r["description"]:
					u["description"] = section(v["description"], "原需求描述", r["description"])
				case !truth(v["description"]) && truth(r["description"]):
					u["description"] = desc
				case truth(r["notes"]):
					u["description"] = section(v["description"], "备注", r["notes"])
				}
				if e = updateRecord(ctx, tx, "work_items", u); e != nil {
					return e
				}
				mapped[id] = linked
				if e = addMapping(ctx, tx, "requirement", id, linked); e != nil {
					return e
				}
				continue
			}
		}
		n, rank, e := allocate(a, str(r["project_id"]))
		if e != nil {
			return e
		}
		status, resolution := requirementStatus(str(r["status"]))
		wi := uuid4()
		typ := "story"
		if epic(kind) {
			typ = "epic"
		}
		item := record{"id": wi, "project_id": r["project_id"], "number": n, "rank": rank, "parent_id": nullable(parent), "title": r["title"], "description": desc, "type": typ, "status": status, "revision": 1, "priority": r["priority"], "owner_id": r["assignee_id"], "reporter_id": r["reporter_id"], "acceptance_criteria": r["acceptance_criteria"], "resolution": resolution, "requirement_kind": kind, "business_value": r["business_value"], "value_outcome": r["value_outcome"], "value_metric": r["value_metric"], "stakeholder": r["stakeholder"], "completion_percentage": 0, "source_summary": "requirement_merge", "created_at": r["created_at"], "updated_at": r["updated_at"], "clarification_questions": []any{}}
		if e = insertRecord(ctx, tx, "work_items", item); e != nil {
			return e
		}
		mapped[id] = wi
		if e = addMapping(ctx, tx, "requirement", id, wi); e != nil {
			return e
		}
		if related != "" {
			if e = addRelated(ctx, tx, wi, related, r["updated_at"]); e != nil {
				return e
			}
		}
	}
	if e = persistAllocations(ctx, tx, a); e != nil {
		return e
	}
	for _, table := range []string{"test_cases", "test_case_drafts", "sprint_items"} {
		if e = execSQL(ctx, tx, "UPDATE "+table+" SET work_item_id=(SELECT work_item_id FROM legacy_id_map m WHERE entity_type='requirement' AND m.legacy_id="+table+".requirement_id) WHERE requirement_id IS NOT NULL AND work_item_id IS NULL"); e != nil {
			return e
		}
	}
	return nil
}
func requirementStatus(s string) (string, any) {
	switch s {
	case "under_review":
		return "needs_review", nil
	case "approved":
		return "ready_for_planning", nil
	case "in_progress":
		return s, nil
	case "implemented":
		return "needs_validation", nil
	case "verified":
		return "done", "done"
	case "rejected":
		return "closed", "wont_do"
	}
	return "needs_triage", nil
}
func issueStatus(s string) (string, any) {
	switch s {
	case "triaged":
		return "ready_for_planning", nil
	case "in_progress":
		return s, nil
	case "in_review":
		return "needs_validation", nil
	case "resolved":
		return "done", "done"
	case "closed":
		return "closed", nil
	}
	return "needs_triage", nil
}
func sprintStatus(s string) string {
	switch s {
	case "in_progress":
		return s
	case "in_review":
		return s
	case "resolved", "closed":
		return "done"
	}
	return "todo"
}
func mergeIssues(ctx context.Context, tx pgx.Tx) error {
	rows, e := records(ctx, tx, "SELECT * FROM issues ORDER BY project_id,created_at,id")
	if e != nil {
		return e
	}
	mapped, e := legacyMappings(ctx, tx, "issue")
	if e != nil {
		return e
	}
	req, e := legacyMappings(ctx, tx, "requirement")
	if e != nil {
		return e
	}
	a, e := allocations(ctx, tx)
	if e != nil {
		return e
	}
	for _, r := range rows {
		id := str(r["id"])
		if mapped[id] != "" {
			continue
		}
		p := str(r["project_id"])
		n, rank, e := allocate(a, p)
		if e != nil {
			return e
		}
		typ := map[string]string{"epic": "epic", "story": "story", "task": "task", "bug": "bug", "incident": "bug", "improvement": "change"}[str(r["issue_type"])]
		if typ == "" {
			typ = "task"
		}
		status, res := issueStatus(str(r["status"]))
		wi := uuid4()
		item := record{"id": wi, "project_id": p, "number": n, "rank": rank, "title": r["summary"], "description": r["description"], "type": typ, "status": status, "revision": 1, "priority": r["priority"], "owner_id": r["assignee_id"], "reporter_id": r["reporter_id"], "acceptance_criteria": r["acceptance_criteria"], "resolution": res, "severity": r["severity"], "environment": r["environment"], "reproduction_steps": r["reproduction_steps"], "story_points": r["story_points"], "due_date": r["due_date"], "completion_percentage": 0, "source_summary": "issue_merge", "created_at": r["created_at"], "updated_at": r["updated_at"], "clarification_questions": []any{}}
		if e = insertRecord(ctx, tx, "work_items", item); e != nil {
			return e
		}
		if e = addMapping(ctx, tx, "issue", id, wi); e != nil {
			return e
		}
		mapped[id] = wi
		var alias bool
		if e = tx.QueryRow(ctx, "SELECT EXISTS(SELECT 1 FROM work_item_key_aliases WHERE key=$1)", r["issue_key"]).Scan(&alias); e != nil {
			return e
		}
		if !alias {
			if e = insertRecord(ctx, tx, "work_item_key_aliases", record{"id": uuid4(), "key": r["issue_key"], "work_item_id": wi, "created_at": r["updated_at"], "updated_at": r["updated_at"]}); e != nil {
				return e
			}
		}
		names := []string{}
		for _, s := range strings.Split(str(r["labels"]), ",") {
			if s = strings.TrimSpace(s); s != "" {
				names = append(names, s)
			}
		}
		if r["issue_type"] == "incident" {
			found := false
			for _, s := range names {
				found = found || s == "incident"
			}
			if !found {
				names = append(names, "incident")
			}
		}
		for _, name := range names {
			lower := cases.Lower(language.Und).String(name)
			old, e := records(ctx, tx, "SELECT id FROM labels WHERE project_id=$1 AND name_lower=$2", p, lower)
			if e != nil {
				return e
			}
			label := ""
			if len(old) > 0 {
				label = str(old[0]["id"])
			} else {
				label = uuid4() // Original script stores the original spelling in name_lower on insert.
				if e = insertRecord(ctx, tx, "labels", record{"id": label, "project_id": p, "name": name, "name_lower": name, "created_at": r["updated_at"], "updated_at": r["updated_at"]}); e != nil {
					return e
				}
			}
			if e = insertRecord(ctx, tx, "work_item_labels", record{"work_item_id": wi, "label_id": label}); e != nil {
				return e
			}
		}
		for _, target := range []string{str(r["related_work_item_id"]), req[str(r["requirement_id"])]} {
			if target != "" {
				if e = addRelated(ctx, tx, wi, target, r["updated_at"]); e != nil {
					return e
				}
			}
		}
		if r["release_id"] != nil {
			if e = insertRecord(ctx, tx, "release_items", record{"id": uuid4(), "release_id": r["release_id"], "work_item_id": wi, "title": r["summary"], "status": "planned", "owner_id": r["assignee_id"], "created_at": r["updated_at"], "updated_at": r["updated_at"]}); e != nil {
				return e
			}
		}
		if r["sprint_id"] != nil {
			it := "task"
			if typ == "bug" {
				it = "bug"
			}
			if e = insertRecord(ctx, tx, "sprint_items", record{"id": uuid4(), "sprint_id": r["sprint_id"], "work_item_id": wi, "item_type": it, "title": r["summary"], "description": r["description"], "status": sprintStatus(str(r["status"])), "assignee_id": r["assignee_id"], "story_points": r["story_points"], "created_at": r["updated_at"], "updated_at": r["updated_at"]}); e != nil {
				return e
			}
		}
		if r["test_case_id"] != nil {
			if e = updateRecord(ctx, tx, "test_cases", record{"id": r["test_case_id"], "work_item_id": wi}); e != nil {
				return e
			}
		}
		if truth(r["ai_triage"]) {
			if e = insertRecord(ctx, tx, "comments", record{"id": uuid4(), "entity_type": "work_item", "entity_id": wi, "author_id": r["reporter_id"], "content": str(r["ai_triage"]) + "\n\n（迁移自原 AI 分诊）", "created_at": r["updated_at"], "updated_at": r["updated_at"]}); e != nil {
				return e
			}
		}
	}
	return persistAllocations(ctx, tx, a)
}
func unmergeIssues(ctx context.Context, tx pgx.Tx) error {
	ids := `SELECT work_item_id FROM legacy_id_map WHERE entity_type='issue'`
	for _, sql := range []string{"DELETE FROM comments WHERE entity_type='work_item' AND entity_id IN (" + ids + ")", "DELETE FROM work_item_links WHERE source_id IN (" + ids + ") OR target_id IN (" + ids + ")", "DELETE FROM release_items WHERE work_item_id IN (" + ids + ")", "DELETE FROM sprint_items WHERE work_item_id IN (" + ids + ")", "UPDATE test_cases SET work_item_id=NULL WHERE work_item_id IN (" + ids + ")", "DELETE FROM work_item_labels WHERE work_item_id IN (" + ids + ")", "DELETE FROM work_item_key_aliases WHERE work_item_id IN (" + ids + ")"} {
		if e := execSQL(ctx, tx, sql); e != nil {
			return e
		}
	}
	m, e := legacyMappings(ctx, tx, "issue")
	if e != nil {
		return e
	}
	if e = execSQL(ctx, tx, "DELETE FROM legacy_id_map WHERE entity_type='issue'"); e != nil {
		return e
	}
	for _, wi := range m {
		if _, e = tx.Exec(ctx, "DELETE FROM work_items WHERE id=$1", wi); e != nil {
			return e
		}
	}
	return nil
}
func assertCoverage(ctx context.Context, tx pgx.Tx, table, kind string) error {
	if e := execSQL(ctx, tx, "LOCK TABLE "+table+", legacy_id_map IN ACCESS EXCLUSIVE MODE"); e != nil {
		return e
	}
	var n int
	if e := tx.QueryRow(ctx, "SELECT count(*) FROM "+table+" r LEFT JOIN legacy_id_map m ON m.entity_type=$1 AND m.legacy_id=r.id WHERE m.id IS NULL", kind).Scan(&n); e != nil {
		return e
	}
	if n > 0 {
		return fmt.Errorf("%d %s row(s) are not mapped in legacy_id_map; refusing to drop %s", n, kind, table)
	}
	return nil
}
