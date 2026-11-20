package store

import (
	"context"
	"fmt"
	"math"
	"slices"
	"strconv"
	"strings"
	"unicode/utf8"

	"github.com/jackc/pgx/v5"
)

func (s *Store) extraDecompositionPayload(ctx context.Context, input ExtraDraftGeneration, item WorkItem, generated map[string]any) (map[string]any, error) {
	rows := extraDraftRows(generated["items"])
	invalid := extraInvalidDraft("ai_invalid_draft_response")
	if len(rows) == 0 || len(rows) > 50 {
		return nil, invalid
	}
	children := make([]WorkItemDecompositionReviewItem, 0, len(rows))
	seen := map[string]bool{}
	for i, raw := range rows {
		row, ok := raw.(map[string]any)
		if !ok {
			return nil, invalid
		}
		id := extraDraftText(row["id"])
		if input.Mode == "acceptance" {
			if id == "" {
				id = fmt.Sprintf("criterion-%d", i+1)
			}
			text := strings.TrimSpace(extraDraftText(row["text"]))
			if text == "" || seen[id] {
				return nil, invalid
			}
			seen[id] = true
			rows[i] = map[string]any{"id": id, "text": text}
			continue
		}
		if id == "" {
			id = fmt.Sprintf("item-%d", i+1)
		}
		row["id"] = id
		var child WorkItemDecompositionReviewItem
		if extraDraftDecode(row, &child) != nil || utf8.RuneCountInString(id) > 100 || strings.TrimSpace(child.Title) == "" || utf8.RuneCountInString(child.Title) > 500 || (child.StoryPoints != nil && *child.StoryPoints < 0) || len(child.Criteria) > 100 || len(child.DependsOn) > 100 {
			return nil, invalid
		}
		if !allowedDirectChildTypes(item.Type)[child.Type] {
			return nil, extraInvalidDraft("ai_invalid_draft_hierarchy")
		}
		if child.Criteria == nil {
			child.Criteria = []string{}
		}
		if child.DependsOn == nil {
			child.DependsOn = []string{}
		}
		children = append(children, child)
		var normalized map[string]any
		if err := extraDraftDecode(child, &normalized); err != nil {
			return nil, err
		}
		if provenance := row["provenance"]; provenance != nil {
			normalized["provenance"] = provenance
		}
		rows[i] = normalized
	}
	if input.Mode == "children" && !validReviewedChildGraph(children) {
		return nil, extraInvalidDraft("ai_invalid_draft_dependencies")
	}
	payload := map[string]any{"mode": input.Mode, "items": rows, "clarification_questions": extraDraftRows(generated["clarification_questions"]), "assumptions": extraDraftRows(generated["assumptions"])}
	if generation, ok := generated["_generation"]; ok {
		payload["generation"] = generation
	}
	return payload, nil
}

func (s *Store) extraIntakePayloads(ctx context.Context, input ExtraDraftGeneration, item WorkItem, generated map[string]any) ([]map[string]any, error) {
	rows := []any{generated}
	batch := input.Kind == "intake_batch"
	if batch {
		rows = extraDraftRows(generated["requirements"])
	}
	invalid := extraInvalidDraft("ai_invalid_draft_response")
	if !batch {
		invalid = extraInvalidDraft("ai_invalid_po_response")
	}
	if len(rows) == 0 || len(rows) > 20 {
		return nil, invalid
	}
	sourceRules := []WikiObject{}
	if input.ItemID != "" {
		rows, err := s.pool.Query(ctx, `SELECT jsonb_build_object('rule_id',rule_id,'rule_version',rule_version,'content_hash',content_hash,
            'given_clause',given_clause,'when_clause',when_clause,'then_clause',then_clause,'assertion_type',assertion_type,
            'assertion_payload',assertion_payload,'verification_method',verification_method,'status',status)
            FROM executable_specs WHERE work_item_id=$1::uuid ORDER BY rule_id`, item.ID)
		if err != nil {
			return nil, err
		}
		defer rows.Close()
		for rows.Next() {
			var rule WikiObject
			if err = rows.Scan(&rule); err != nil {
				return nil, err
			}
			sourceRules = append(sourceRules, rule)
		}
		if err = rows.Err(); err != nil {
			return nil, err
		}
	}
	payloads := make([]map[string]any, 0, len(rows))
	for _, raw := range rows {
		row, ok := raw.(map[string]any)
		if !ok {
			return nil, invalid
		}
		title := strings.TrimSpace(extraDraftText(row["title"]))
		description, ok := row["description"].(string)
		if batch && (title == "" || !ok) {
			return nil, invalid
		}
		if title == "" {
			title = truncateRunes(strings.TrimSpace(input.Text), 200)
			if title == "" {
				title = "未整理事项"
			}
		}
		kind := strings.ToLower(extraDraftText(row["type"]))
		switch kind {
		case "feature":
			kind = "requirement"
		case "enhancement":
			kind = "change"
		}
		if !slices.Contains(workItemTypes, kind) {
			kind = "task"
		}
		priority := strings.ToLower(extraDraftText(row["priority"]))
		if !validExtraPriority(priority) {
			priority = "medium"
		}
		if description == "" {
			description = input.Text
		}
		summary := extraDraftText(row["intent_summary"])
		if summary == "" || batch {
			summary = description
			if !batch {
				summary = strings.TrimSpace(input.Text)
				if summary == "" {
					summary = "待澄清需求"
				}
			}
		}
		questions := []map[string]any{}
		for _, question := range extraDraftRows(row["clarification_questions"]) {
			text := strings.TrimSpace(extraDraftText(question))
			if fields, ok := question.(map[string]any); ok {
				text = strings.TrimSpace(extraDraftText(fields["question"]))
			}
			if text == "" {
				continue
			}
			var id string
			if err := s.pool.QueryRow(ctx, `SELECT gen_random_uuid()::text`).Scan(&id); err != nil {
				return nil, err
			}
			questions = append(questions, map[string]any{"id": id, "question": text, "answer": nil, "required": true})
		}
		specs := []map[string]any{}
		if !batch {
			for _, raw := range extraDraftRows(row["executable_specs"]) {
				var spec ExtraSpecInput
				if extraDraftDecode(raw, &spec) != nil || strings.TrimSpace(spec.Given) == "" || strings.TrimSpace(spec.When) == "" || strings.TrimSpace(spec.Then) == "" {
					continue
				}
				switch spec.Type {
				case "unit_test", "api_contract", "regex_output", "manual_observation":
				default:
					spec.Type = "manual_observation"
				}
				if spec.RuleID == nil {
					var id string
					if err := s.pool.QueryRow(ctx, `SELECT gen_random_uuid()::text`).Scan(&id); err != nil {
						return nil, err
					}
					spec.RuleID = &id
				}
				manual := "manual"
				spec.Method, spec.Auto = &manual, false
				if err := spec.validate(); err != nil {
					return nil, invalid
				}
				var proposal map[string]any
				if err := extraDraftDecode(spec, &proposal); err != nil {
					return nil, err
				}
				proposal["origin"] = "llm"
				specs = append(specs, proposal)
			}
		}
		edgeCases := normalizedIntakeStrings(row["edge_cases"])
		scope, nonGoals := normalizedIntakeStrings(row["scope"]), normalizedIntakeStrings(row["non_goals"])
		if batch {
			edgeCases, scope, nonGoals = []string{}, []string{}, []string{}
		} else if len(specs) < 3 || len(questions) == 0 || len(edgeCases) == 0 {
			return nil, invalid
		}
		var acceptance any
		if text, ok := row["acceptance_criteria"].(string); ok {
			acceptance = text
		}
		payload := map[string]any{
			"title": title, "description": description, "type": kind, "priority": priority, "acceptance_criteria": acceptance, "raw_text": input.Text,
			"source":         map[string]any{"type": input.SourceType, "url": input.URL, "reference": input.Reference},
			"intent_summary": summary, "clarification_questions": questions, "scope": scope, "non_goals": nonGoals, "edge_cases": edgeCases,
			"executable_specs": specs, "source_rules": sourceRules, "degraded": false, "po_mode": "llm", "reviewed_revision": nil,
			"labels": extraDraftRows(row["labels"]), "parent_id": nil, "owner_id": nil, "component_ids": []string{}, "component_suggestions": extraDraftRows(row["component_suggestions"]), "parent_suggestion": row["parent_suggestion"], "suggestion_reason": row["reason"],
		}
		if provenance, ok := row["provenance"]; ok {
			payload["provenance"] = provenance
		}
		payloads = append(payloads, payload)
	}
	return payloads, nil
}

func normalizedIntakeStrings(value any) []string {
	result := []string{}
	for _, raw := range extraDraftRows(value) {
		if text := strings.TrimSpace(extraDraftText(raw)); text != "" {
			result = append(result, text)
		}
	}
	return result
}

func validExtraPriority(value string) bool {
	switch value {
	case "critical", "high", "medium", "low":
		return true
	}
	return false
}

func (s *Store) extraTriageOptions(ctx context.Context, item WorkItem) (map[string][]map[string]any, error) {
	options := map[string][]map[string]any{}
	for _, query := range []struct {
		key, sql string
		args     []any
	}{
		{"members", `SELECT jsonb_build_object('user_id',u.id,'name',COALESCE(NULLIF(u.full_name,''),u.username),'role',u.role) FROM users u WHERE u.is_active AND u.user_kind='human' AND (u.role='admin' OR u.id IN (SELECT owner_id FROM projects WHERE id=$1::uuid UNION SELECT user_id FROM project_members WHERE project_id=$1::uuid UNION SELECT tm.user_id FROM team_members tm JOIN project_teams pt ON pt.team_id=tm.team_id WHERE pt.project_id=$1::uuid)) ORDER BY u.full_name,u.username,u.id`, []any{item.ProjectID}},
		{"components", `SELECT jsonb_build_object('id',id,'name',name) FROM components WHERE project_id=$1::uuid ORDER BY name,id`, []any{item.ProjectID}},
		{"labels", `SELECT jsonb_build_object('id',id,'name',name) FROM labels WHERE project_id=$1::uuid ORDER BY name,id`, []any{item.ProjectID}},
		{"parents", `SELECT jsonb_build_object('id',id,'title',title,'type',type) FROM work_items WHERE project_id=$1::uuid AND id<>$2::uuid ORDER BY type,number LIMIT 200`, []any{item.ProjectID, item.ID}},
	} {
		rows, err := s.pool.Query(ctx, query.sql, query.args...)
		if err != nil {
			return nil, err
		}
		values, err := pgx.CollectRows(rows, pgx.RowTo[map[string]any])
		if err != nil {
			return nil, err
		}
		if values == nil {
			values = []map[string]any{}
		}
		if query.key == "parents" {
			filtered := make([]map[string]any, 0, 50)
			for _, row := range values {
				if allowedDirectChildTypes(extraDraftText(row["type"]))[item.Type] {
					filtered = append(filtered, row)
				}
				if len(filtered) == 50 {
					break
				}
			}
			values = filtered
		}
		options[query.key] = values
	}
	return options, nil
}

func extraTriagePayload(generated map[string]any, options map[string][]map[string]any) (map[string]any, error) {
	rows, ok := generated["recommendations"].([]any)
	if !ok {
		return nil, extraInvalidDraft("ai_invalid_triage_response")
	}
	members := map[string]map[string]any{}
	for _, member := range options["members"] {
		members[extraDraftText(member["user_id"])] = member
	}
	recommendations := []map[string]any{}
	reasons := map[string]string{}
	best := extraDraftText(generated["best_match"])
	for _, raw := range rows {
		row, ok := raw.(map[string]any)
		if !ok {
			continue
		}
		id := extraDraftText(row["user_id"])
		if _, seen := reasons[id]; seen || members[id] == nil {
			continue
		}
		score, _ := strconv.ParseFloat(fmt.Sprint(row["score"]), 64)
		if math.IsNaN(score) || math.IsInf(score, 0) {
			score = 0
		}
		reason := extraTriageReason(row["reason"])
		reasons[id] = reason
		recommendations = append(recommendations, map[string]any{"user_id": id, "name": members[id]["name"], "score": min(100, max(0, score)), "reason": reason})
	}
	if _, ok := reasons[best]; !ok {
		best = ""
		if len(recommendations) > 0 {
			best = extraDraftText(recommendations[0]["user_id"])
		}
	}
	suggestions := map[string]any{"owner_id": map[string]any{"value": nullableString(best), "reason": reasons[best]}}
	delete(options, "members")
	valid := map[string]map[string]bool{}
	for key, rows := range options {
		valid[key] = map[string]bool{}
		for _, row := range rows {
			valid[key][extraDraftText(row["id"])] = true
		}
	}
	for _, field := range []struct{ key, reason, options string }{
		{"type", "type_reason", ""}, {"priority", "priority_reason", ""}, {"component_id", "component_reason", "components"}, {"parent_id", "parent_reason", "parents"},
	} {
		value := extraDraftText(generated["suggested_"+field.key])
		allowed := (field.key == "type" && slices.Contains(workItemTypes, value)) || (field.key == "priority" && validExtraPriority(value)) || valid[field.options][value]
		var selected any
		if allowed {
			selected = value
		}
		suggestions[field.key] = map[string]any{"value": selected, "reason": extraTriageReason(generated[field.reason])}
	}
	labels := []string{}
	for _, raw := range extraDraftRows(generated["suggested_label_ids"]) {
		id := extraDraftText(raw)
		if valid["labels"][id] {
			labels = append(labels, id)
			delete(valid["labels"], id)
		}
	}
	suggestions["label_ids"] = map[string]any{"value": labels, "reason": extraTriageReason(generated["label_reason"])}
	return map[string]any{"suggestions": suggestions, "recommendations": recommendations, "options": options}, nil
}

func extraTriageReason(raw any) string {
	if raw == nil {
		return ""
	}
	reason := []rune(fmt.Sprint(raw))
	return string(reason[:min(len(reason), 2000)])
}
