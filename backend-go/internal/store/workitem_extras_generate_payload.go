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

// extraDecompositionPayload renders the decomposition draft payload from the model
// response. It accepts 1 to 50 rows, normalizes missing ids, validates every
// child field and the child hierarchy, and rejects a malformed response with
// ai_invalid_draft_response or ai_invalid_draft_hierarchy. In "children" mode the
// dependency graph must be acyclic. It only reads.
func (s *Store) extraDecompositionPayload(ctx context.Context, input ExtraDraftGeneration, item WorkItem, generated map[string]any) (map[string]any, error) {
	rows := extraDraftRows(generated["items"])
	invalid := extraInvalidDraft("ai_invalid_draft_response")
	if len(rows) == 0 || len(rows) > 50 {
		return nil, invalid
	}
	children, err := wiExtraDecompositionRows(input, rows, item.Type, invalid)
	if err != nil {
		return nil, err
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

// wiExtraDecompositionRows normalizes the generated rows in place and returns the
// typed children for the dependency check. Acceptance rows carry only an id and a
// text; child rows keep the provenance of the model row.
func wiExtraDecompositionRows(input ExtraDraftGeneration, rows []any, parentType string, invalid error) ([]WorkItemDecompositionReviewItem, error) {
	children := make([]WorkItemDecompositionReviewItem, 0, len(rows))
	seen := map[string]bool{}
	for index, raw := range rows {
		row, ok := raw.(map[string]any)
		if !ok {
			return nil, invalid
		}
		if input.Mode == "acceptance" {
			normalized, ok := wiExtraAcceptanceRow(row, index, seen)
			if !ok {
				return nil, invalid
			}
			rows[index] = normalized
			continue
		}
		child, normalized, err := wiExtraChildRow(row, index, parentType, invalid)
		if err != nil {
			return nil, err
		}
		children = append(children, child)
		rows[index] = normalized
	}
	return children, nil
}

// wiExtraAcceptanceRow normalizes one acceptance criterion row. The id defaults to
// "criterion-N" and must be unique inside the response; the text must not be
// empty. The bool is false for a rejected row.
func wiExtraAcceptanceRow(row map[string]any, index int, seen map[string]bool) (map[string]any, bool) {
	id := extraDraftText(row["id"])
	if id == "" {
		id = fmt.Sprintf("criterion-%d", index+1)
	}
	text := strings.TrimSpace(extraDraftText(row["text"]))
	if text == "" || seen[id] {
		return nil, false
	}
	seen[id] = true
	return map[string]any{"id": id, "text": text}, true
}

// wiExtraChildRow validates one generated child row and returns the typed child
// plus its normalized payload row. The id defaults to "item-N".
func wiExtraChildRow(row map[string]any, index int, parentType string, invalid error) (WorkItemDecompositionReviewItem, map[string]any, error) {
	id := extraDraftText(row["id"])
	if id == "" {
		id = fmt.Sprintf("item-%d", index+1)
	}
	row["id"] = id
	var child WorkItemDecompositionReviewItem
	if extraDraftDecode(row, &child) != nil || !wiExtraChildValid(id, child) {
		return child, nil, invalid
	}
	if !allowedDirectChildTypes(parentType)[child.Type] {
		return child, nil, extraInvalidDraft("ai_invalid_draft_hierarchy")
	}
	if child.Criteria == nil {
		child.Criteria = []string{}
	}
	if child.DependsOn == nil {
		child.DependsOn = []string{}
	}
	var normalized map[string]any
	if err := extraDraftDecode(child, &normalized); err != nil {
		return child, nil, err
	}
	if provenance := row["provenance"]; provenance != nil {
		normalized["provenance"] = provenance
	}
	return child, normalized, nil
}

// wiExtraChildValid applies the field limits of one generated child row: id up to
// 100 runes, a non-empty title up to 500 runes, no negative story points and at
// most 100 criteria and dependencies.
func wiExtraChildValid(id string, child WorkItemDecompositionReviewItem) bool {
	if utf8.RuneCountInString(id) > 100 || strings.TrimSpace(child.Title) == "" || utf8.RuneCountInString(child.Title) > 500 {
		return false
	}
	if child.StoryPoints != nil && *child.StoryPoints < 0 {
		return false
	}
	return len(child.Criteria) <= 100 && len(child.DependsOn) <= 100
}

// extraIntakePayloads renders the intake draft payloads from the model response. A
// batch request accepts 1 to 20 requirement rows, a single request accepts one
// object. Every payload carries the executable specs the source item already
// stores, fresh ids for the clarification questions and specs, and the source
// metadata. A single request must return at least three specs, one clarification
// question and one edge case. It only reads.
func (s *Store) extraIntakePayloads(ctx context.Context, input ExtraDraftGeneration, item WorkItem, generated map[string]any) ([]map[string]any, error) {
	rows, batch, err := wiExtraIntakeRows(input, generated)
	if err != nil {
		return nil, err
	}
	invalid := wiExtraIntakeRefusal(batch)
	sourceRules, err := s.wiExtraIntakeSourceRules(ctx, item)
	if err != nil {
		return nil, err
	}
	payloads := make([]map[string]any, 0, len(rows))
	for _, raw := range rows {
		row, ok := raw.(map[string]any)
		if !ok {
			return nil, invalid
		}
		payload, err := s.wiExtraIntakePayload(ctx, input, row, batch, sourceRules, invalid)
		if err != nil {
			return nil, err
		}
		payloads = append(payloads, payload)
	}
	return payloads, nil
}

// wiExtraIntakeRows selects the requirement rows of one response and reports the
// batch mode. A response with no row or more than 20 rows is refused.
func wiExtraIntakeRows(input ExtraDraftGeneration, generated map[string]any) ([]any, bool, error) {
	batch := input.Kind == "intake_batch"
	rows := []any{generated}
	if batch {
		rows = extraDraftRows(generated["requirements"])
	}
	if len(rows) == 0 || len(rows) > 20 {
		return nil, batch, wiExtraIntakeRefusal(batch)
	}
	return rows, batch, nil
}

// wiExtraIntakeRefusal returns the refusal error that a malformed intake response
// yields for the given mode.
func wiExtraIntakeRefusal(batch bool) error {
	if !batch {
		return extraInvalidDraft("ai_invalid_po_response")
	}
	return extraInvalidDraft("ai_invalid_draft_response")
}

// wiExtraIntakeSourceRules loads the executable specs a source item already stores,
// so a regenerated intake draft keeps them. It only reads.
func (s *Store) wiExtraIntakeSourceRules(ctx context.Context, item WorkItem) ([]WikiObject, error) {
	if item.ID == "" {
		return []WikiObject{}, nil
	}
	rows, err := s.pool.Query(ctx, `SELECT jsonb_build_object('rule_id',rule_id,'rule_version',rule_version,'content_hash',content_hash,
            'given_clause',given_clause,'when_clause',when_clause,'then_clause',then_clause,'assertion_type',assertion_type,
            'assertion_payload',assertion_payload,'verification_method',verification_method,'status',status)
            FROM executable_specs WHERE work_item_id=$1::uuid ORDER BY rule_id`, item.ID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	sourceRules := []WikiObject{}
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
	return sourceRules, nil
}

// wiExtraIntakePayload renders one intake payload row from its normalized fields,
// questions, specs and structure lists.
func (s *Store) wiExtraIntakePayload(ctx context.Context, input ExtraDraftGeneration, row map[string]any, batch bool, sourceRules []WikiObject, invalid error) (map[string]any, error) {
	fields, err := wiExtraIntakeCore(input, row, batch, invalid)
	if err != nil {
		return nil, err
	}
	questions, err := s.wiExtraIntakeQuestions(ctx, row)
	if err != nil {
		return nil, err
	}
	specs, err := s.wiExtraIntakeSpecs(ctx, row, batch, invalid)
	if err != nil {
		return nil, err
	}
	edgeCases, scope, nonGoals, err := wiExtraIntakeStructure(row, batch, specs, questions, invalid)
	if err != nil {
		return nil, err
	}
	var acceptance any
	if text, ok := row["acceptance_criteria"].(string); ok {
		acceptance = text
	}
	payload := map[string]any{
		"title": fields.Title, "description": fields.Description, "type": fields.Type, "priority": fields.Priority, "acceptance_criteria": acceptance, "raw_text": input.Text,
		"source":         map[string]any{"type": input.SourceType, "url": input.URL, "reference": input.Reference},
		"intent_summary": fields.Summary, "clarification_questions": questions, "scope": scope, "non_goals": nonGoals, "edge_cases": edgeCases,
		"executable_specs": specs, "source_rules": sourceRules, "degraded": false, "po_mode": "llm", "reviewed_revision": nil,
		"labels": extraDraftRows(row["labels"]), "parent_id": nil, "owner_id": nil, "component_ids": []string{}, "component_suggestions": extraDraftRows(row["component_suggestions"]), "parent_suggestion": row["parent_suggestion"], "suggestion_reason": row["reason"],
	}
	if provenance, ok := row["provenance"]; ok {
		payload["provenance"] = provenance
	}
	return payload, nil
}

// wiExtraIntakeFields holds the normalized scalar fields of one intake row.
type wiExtraIntakeFields struct {
	Title       string
	Description string
	Type        string
	Priority    string
	Summary     string
}

// wiExtraIntakeCore normalizes the scalar fields of one intake row. A batch row
// must carry a title and a description; a single row falls back to the raw text.
// The intent summary copies the description for batch rows and the raw text for
// single rows.
func wiExtraIntakeCore(input ExtraDraftGeneration, row map[string]any, batch bool, invalid error) (wiExtraIntakeFields, error) {
	fields := wiExtraIntakeFields{Title: strings.TrimSpace(extraDraftText(row["title"])), Type: wiExtraIntakeType(row["type"]), Priority: strings.ToLower(extraDraftText(row["priority"]))}
	description, described := row["description"].(string)
	if batch && (fields.Title == "" || !described) {
		return wiExtraIntakeFields{}, invalid
	}
	if fields.Title == "" {
		fields.Title = truncateRunes(strings.TrimSpace(input.Text), 200)
		if fields.Title == "" {
			fields.Title = "未整理事项"
		}
	}
	if !validExtraPriority(fields.Priority) {
		fields.Priority = "medium"
	}
	if description == "" {
		description = input.Text
	}
	fields.Description = description
	fields.Summary = extraDraftText(row["intent_summary"])
	if fields.Summary == "" || batch {
		fields.Summary = description
		if !batch {
			fields.Summary = strings.TrimSpace(input.Text)
			if fields.Summary == "" {
				fields.Summary = "待澄清需求"
			}
		}
	}
	return fields, nil
}

// wiExtraIntakeType maps a model type name to a stored work item type, defaulting
// to "task". "feature" becomes "requirement" and "enhancement" becomes "change".
func wiExtraIntakeType(value any) string {
	kind := strings.ToLower(extraDraftText(value))
	switch kind {
	case "feature":
		kind = "requirement"
	case "enhancement":
		kind = "change"
	}
	if !slices.Contains(workItemTypes, kind) {
		kind = "task"
	}
	return kind
}

// wiExtraIntakeQuestions renders the clarification questions of one intake row. An
// empty text is skipped and each kept question receives a fresh id. Stored
// questions are required and carry no answer yet.
func (s *Store) wiExtraIntakeQuestions(ctx context.Context, row map[string]any) ([]map[string]any, error) {
	questions := []map[string]any{}
	for _, question := range extraDraftRows(row["clarification_questions"]) {
		text := strings.TrimSpace(extraDraftText(question))
		if fields, ok := question.(map[string]any); ok {
			text = strings.TrimSpace(extraDraftText(fields["question"]))
		}
		if text == "" {
			continue
		}
		id, err := s.wiExtraGeneratedUUID(ctx)
		if err != nil {
			return nil, err
		}
		questions = append(questions, map[string]any{"id": id, "question": text, "answer": nil, "required": true})
	}
	return questions, nil
}

// wiExtraGeneratedUUID asks the database for one new uuid text value.
func (s *Store) wiExtraGeneratedUUID(ctx context.Context) (string, error) {
	var id string
	err := s.pool.QueryRow(ctx, `SELECT gen_random_uuid()::text`).Scan(&id)
	return id, err
}

// wiExtraIntakeSpecs renders the executable specs of one single intake row. Batch
// rows carry no specs.
func (s *Store) wiExtraIntakeSpecs(ctx context.Context, row map[string]any, batch bool, invalid error) ([]map[string]any, error) {
	specs := []map[string]any{}
	if batch {
		return specs, nil
	}
	for _, raw := range extraDraftRows(row["executable_specs"]) {
		spec, ok, err := s.wiExtraIntakeSpec(ctx, raw, invalid)
		if err != nil {
			return nil, err
		}
		if !ok {
			continue
		}
		specs = append(specs, spec)
	}
	return specs, nil
}

// wiExtraIntakeSpec validates one model spec and renders it as a payload proposal.
// A spec with an empty given, when or then clause is skipped; an unknown assertion
// type degrades to manual_observation; a spec without a rule id gets a fresh one,
// and every spec is marked manual and not auto-verifiable. A spec that fails
// validation returns the refusal.
func (s *Store) wiExtraIntakeSpec(ctx context.Context, raw any, invalid error) (map[string]any, bool, error) {
	var spec ExtraSpecInput
	if extraDraftDecode(raw, &spec) != nil || strings.TrimSpace(spec.Given) == "" || strings.TrimSpace(spec.When) == "" || strings.TrimSpace(spec.Then) == "" {
		return nil, false, nil
	}
	switch spec.Type {
	case "unit_test", "api_contract", "regex_output", "manual_observation":
	default:
		spec.Type = "manual_observation"
	}
	if spec.RuleID == nil {
		id, err := s.wiExtraGeneratedUUID(ctx)
		if err != nil {
			return nil, false, err
		}
		spec.RuleID = &id
	}
	manual := "manual"
	spec.Method, spec.Auto = &manual, false
	if err := spec.validate(); err != nil {
		return nil, false, invalid
	}
	var proposal map[string]any
	if err := extraDraftDecode(spec, &proposal); err != nil {
		return nil, false, err
	}
	proposal["origin"] = "llm"
	return proposal, true, nil
}

// wiExtraIntakeStructure returns the edge cases, scope and non-goals of one row and
// enforces the single-request minimums: at least three specs, one clarification
// question and one edge case. A batch row carries none of these lists.
func wiExtraIntakeStructure(row map[string]any, batch bool, specs, questions []map[string]any, invalid error) ([]string, []string, []string, error) {
	edgeCases := normalizedIntakeStrings(row["edge_cases"])
	scope, nonGoals := normalizedIntakeStrings(row["scope"]), normalizedIntakeStrings(row["non_goals"])
	if batch {
		return []string{}, []string{}, []string{}, nil
	}
	if len(specs) < 3 || len(questions) == 0 || len(edgeCases) == 0 {
		return nil, nil, nil, invalid
	}
	return edgeCases, scope, nonGoals, nil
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

// extraTriagePayload renders the triage draft payload from the model response. It
// keeps only recommended members that exist in the candidate list, clamps the
// score to 0..100, drops duplicate recommendations, and blanks the best match
// when the model names an unknown member. Suggested type, priority, component,
// parent and labels are kept only when they match the candidate options; every
// suggestion carries its reason. A response without a recommendations array is
// rejected. It only reads.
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
