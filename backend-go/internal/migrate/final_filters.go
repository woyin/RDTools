package migrate

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"github.com/jackc/pgx/v5"
	"os"
	"strings"
)

var filterFields = map[string]string{"title": "text", "description": "text", "type": "type", "status": "status", "priority": "priority", "owner_id": "assignee", "project_id": "project", "parent_id": "parent", "due_date": "due", "created_at": "created", "updated_at": "updated"}

func filterValue(v any) string {
	switch v {
	case nil:
		return "None"
	case true:
		return "True"
	case false:
		return "False"
	}
	return str(v)
}
func quoteRQL(s string) (string, bool) {
	if strings.Contains(s, "'") {
		if strings.Contains(s, `"`) {
			return "", false
		}
		return `"` + s + `"`, true
	}
	return "'" + s + "'", true
}
func conditionsRQL(conditions any, sortValue any, projects map[string]string) (string, []string) {
	var rawConditions []map[string]json.RawMessage
	if raw, ok := conditions.(string); ok {
		_ = json.Unmarshal([]byte(raw), &rawConditions)
		if json.Unmarshal([]byte(raw), &conditions) != nil {
			return "", []string{"invalid conditions JSON"}
		}
	}
	list, ok := conditions.([]any)
	if !ok {
		return "", []string{"conditions is not an array"}
	}
	parts, reports := []string{}, []string{}
	for conditionIndex, v := range list {
		c, ok := v.(map[string]any)
		if !ok {
			continue
		}
		field, ok := c["field"].(string)
		if !ok {
			continue
		}
		op, ok := c["operator"].(string)
		if !ok {
			continue
		}
		value := c["value"]
		switch v := value.(type) {
		case map[string]any:
			continue
		case bool:
			// FilterCondition validates a scalar boolean through its integer union.
			value = 0
			if v {
				value = 1
			}
		}
		f := filterFields[field]
		reject := func(reason string) { reports = append(reports, field+"/"+op+": "+reason) }
		if f == "" {
			reject("unsupported field")
			continue
		}
		if f != "text" && (op == "is_empty" || op == "is_not_empty") {
			suffix := "IS EMPTY"
			if op == "is_not_empty" {
				suffix = "IS NOT EMPTY"
			}
			parts = append(parts, f+" "+suffix)
			continue
		}
		operator := map[string]string{"eq": "=", "ne": "!=", "gt": ">", "gte": ">=", "lt": "<", "lte": "<=", "in": "IN"}[op]
		if f == "text" {
			operator = map[string]string{"contains": "~", "not_contains": "!~"}[op]
		}
		if operator == "" {
			reject("unsupported operator")
			continue
		}
		values, ok := value.([]any)
		if !ok {
			values = []any{value}
		}
		rendered := []string{}
		valid := len(values) > 0
		for valueIndex, v := range values {
			if v == nil {
				valid = false
				break
			}
			text := filterValue(v)
			// Nested list/dict values use Python repr in the historical converter.
			if conditionIndex < len(rawConditions) {
				var rawValues []json.RawMessage
				if json.Unmarshal(rawConditions[conditionIndex]["value"], &rawValues) == nil && valueIndex < len(rawValues) {
					raw := bytes.TrimSpace(rawValues[valueIndex])
					if len(raw) > 0 && (raw[0] == '[' || raw[0] == '{') {
						text = pythonJSONRepr(raw)
					}
				}
			}
			if f == "project" {
				normalized := strings.ReplaceAll(text, "-", "")
				if key, ok := projects[normalized]; ok {
					text = key
				}
			}
			q, ok := quoteRQL(text)
			if !ok {
				valid = false
				break
			}
			rendered = append(rendered, q)
		}
		if !valid {
			reject("missing or unquotable value")
			continue
		}
		if operator == "IN" {
			parts = append(parts, f+" IN ("+strings.Join(rendered, ", ")+")")
		} else {
			parts = append(parts, f+" "+operator+" "+rendered[0])
		}
	}
	if len(parts) == 0 {
		return "", reports
	}
	rql := strings.Join(parts, " AND ")
	if raw, ok := sortValue.(string); ok {
		if json.Unmarshal([]byte(raw), &sortValue) != nil {
			sortValue = nil
		}
	}
	if s, ok := sortValue.(map[string]any); ok {
		field := filterFields[str(s["field"])]
		direction := "DESC"
		if v, ok := s["direction"]; ok {
			direction = strings.ToUpper(filterValue(v))
		}
		if field != "" && (direction == "ASC" || direction == "DESC") {
			rql += " ORDER BY " + field + " " + direction
		}
	}
	return rql, reports
}
func convertFilters(ctx context.Context, tx pgx.Tx) error {
	p, e := records(ctx, tx, "SELECT id,key FROM projects")
	if e != nil {
		return e
	}
	keys := map[string]string{}
	for _, r := range p {
		keys[strings.ReplaceAll(str(r["id"]), "-", "")] = str(r["key"])
	}
	rows, e := records(ctx, tx, "SELECT id,name,conditions,sort FROM saved_filters")
	if e != nil {
		return e
	}
	converted := 0
	for _, r := range rows {
		rql, report := conditionsRQL(r["conditions"], r["sort"], keys)
		if len(report) > 0 {
			fmt.Fprintf(os.Stderr, "[filters-rql-migration] saved_filter %s (%s): %v\n", r["id"], r["name"], report)
		}
		if rql != "" {
			converted++
			if e = updateRecord(ctx, tx, "saved_filters", record{"id": r["id"], "rql": rql}); e != nil {
				return e
			}
		}
	}
	fmt.Fprintf(os.Stderr, "[filters-rql-migration] converted=%d skipped=%d total=%d\n", converted, len(rows)-converted, len(rows))
	return nil
}
func dropIssues(ctx context.Context, tx pgx.Tx) error {
	if e := assertCoverage(ctx, tx, "issues", "issue"); e != nil {
		return e
	}
	return execSQL(ctx, tx, `ALTER TABLE work_items ADD COLUMN source_key VARCHAR(255);
 UPDATE work_items SET source_key=(SELECT i.source_key FROM issues i JOIN legacy_id_map m ON m.entity_type='issue' AND m.legacy_id=i.id WHERE m.work_item_id=work_items.id) WHERE EXISTS(SELECT 1 FROM issues i JOIN legacy_id_map m ON m.entity_type='issue' AND m.legacy_id=i.id WHERE m.work_item_id=work_items.id AND i.source_key IS NOT NULL);
 ALTER TABLE work_items ADD CONSTRAINT uq_work_items_source_key UNIQUE(source_key); DROP TABLE issues;`)
}
