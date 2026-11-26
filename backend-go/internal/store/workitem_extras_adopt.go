package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// applyExtraTriage applies the selected triage suggestions to the source work
// item inside the caller's transaction. Fields go through UpdateWorkItemTx
// (CAS on the draft source revision); component links are replaced afterwards.
// Every selected field is validated against the draft payload. A repeated,
// missing or invalid field returns a 422 refusal.
func (s *Store) applyExtraTriage(ctx context.Context, tx pgx.Tx, p authz.Principal, item WorkItem, draft RefinementDraft, payload map[string]any, selected []string) ([]string, error) {
	if len(selected) == 0 {
		return nil, aiRefusal(422, "请选择至少一个有效分诊字段")
	}
	suggestions, _ := payload["suggestions"].(map[string]any)
	state := &wiExtraTriageState{fields: map[string]any{}, seen: map[string]bool{}}
	for _, field := range selected {
		suggestion, _ := suggestions[field].(map[string]any)
		value, ok := suggestion["value"]
		if state.seen[field] || !ok {
			return nil, aiRefusal(422, "请选择有效分诊字段")
		}
		state.seen[field] = true
		if err := wiExtraTriageField(ctx, tx, draft, payload, field, value, state); err != nil {
			return nil, err
		}
	}
	_, err := s.UpdateWorkItemTx(ctx, tx, p.UserID, p.IsAdmin, item.ID, WorkItemUpdate{Entrypoint: "ai_work_item_triage", ExpectedRevision: draft.SourceRevision, Fields: state.fields, Labels: state.labels})
	if err != nil {
		return nil, err
	}
	if state.seen["component_id"] {
		if _, err = tx.Exec(ctx, `DELETE FROM work_item_components WHERE work_item_id=$1::uuid`, item.ID); err != nil {
			return nil, err
		}
		if err = extraAssignedComponents(ctx, tx, draft.ProjectID, item.ID, state.components); err != nil {
			return nil, err
		}
	}
	return []string{item.ID}, nil
}

// wiExtraTriageState collects the validated triage suggestions.
type wiExtraTriageState struct {
	fields     map[string]any
	seen       map[string]bool
	components []string
	labels     *[]string
}

// wiExtraTriageField validates one suggestion and records it in state. Label
// suggestions read the labels table in tx.
func wiExtraTriageField(ctx context.Context, tx pgx.Tx, draft RefinementDraft, payload map[string]any, field string, value any, state *wiExtraTriageState) error {
	switch field {
	case "priority":
		if !validExtraPriority(extraDraftText(value)) {
			return aiRefusal(422, "优先级建议无效")
		}
		state.fields[field] = value
	case "type":
		if !slices.ContainsFunc(workItemTypes, func(kind string) bool { return kind == value }) {
			return aiRefusal(422, "事项类型建议无效")
		}
		state.fields[field] = value
	case "owner_id":
		if value == nil {
			return nil
		}
		id := extraDraftText(value)
		if !automationUUID(id) || !triageCandidateIDs(payload["recommendations"], "user_id")[id] {
			return aiRefusal(422, "责任人不在本草稿的项目成员列表中")
		}
		state.fields[field] = id
	case "parent_id":
		if value != nil && !automationUUID(extraDraftText(value)) {
			return aiRefusal(422, "父级事项建议无效")
		}
		state.fields[field] = value
	case "component_id":
		if value != nil {
			state.components = []string{extraDraftText(value)}
		}
	case "label_ids":
		names, err := wiExtraTriageLabelNames(ctx, tx, draft.ProjectID, value)
		if err != nil {
			return err
		}
		state.labels = &names
	default:
		return aiRefusal(422, "请选择有效分诊字段")
	}
	return nil
}

// wiExtraTriageLabelNames resolves suggested label IDs to names. Every label
// must exist in the draft's project.
func wiExtraTriageLabelNames(ctx context.Context, tx pgx.Tx, projectID string, value any) ([]string, error) {
	var ids []string
	if value == nil || extraDraftDecode(value, &ids) != nil {
		return nil, aiRefusal(422, "标签建议无效")
	}
	names := make([]string, 0, len(ids))
	for _, id := range ids {
		if !automationUUID(id) {
			return nil, aiRefusal(422, "标签建议无效")
		}
		var name string
		err := tx.QueryRow(ctx, `SELECT name FROM labels WHERE id=$1::uuid AND project_id=$2::uuid`, id, projectID).Scan(&name)
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, aiRefusal(422, "标签必须属于当前项目")
		}
		if err != nil {
			return nil, err
		}
		names = append(names, name)
	}
	return names, nil
}

func (s *Store) applyExtraIntake(ctx context.Context, tx pgx.Tx, p authz.Principal, item WorkItem, draft RefinementDraft, payload map[string]any, revision int) (string, error) {
	var brief struct {
		Title       string           `json:"title"`
		Description *string          `json:"description"`
		Type        string           `json:"type"`
		Priority    string           `json:"priority"`
		Acceptance  *string          `json:"acceptance_criteria"`
		Questions   json.RawMessage  `json:"clarification_questions"`
		Parent      *string          `json:"parent_id"`
		Owner       *string          `json:"owner_id"`
		Labels      []string         `json:"labels"`
		Components  []string         `json:"component_ids"`
		Specs       []ExtraSpecInput `json:"executable_specs"`
	}
	if err := extraDraftDecode(payload, &brief); err != nil {
		return "", err
	}
	constraints := extraIntakeConstraints(payload)
	updating := item.ID != ""
	var err error
	if updating {
		item, err = s.UpdateWorkItemTx(ctx, tx, p.UserID, p.IsAdmin, item.ID, WorkItemUpdate{Entrypoint: "intake_draft", ExpectedRevision: draft.SourceRevision, Fields: map[string]any{
			"title": brief.Title, "description": extraOptionalText(brief.Description), "type": brief.Type, "priority": brief.Priority, "acceptance_criteria": extraOptionalText(brief.Acceptance), "execution_constraints": extraOptionalText(constraints), "clarification_questions": string(brief.Questions),
		}})
	} else {
		item, err = s.CreateWorkItemTx(ctx, tx, p.UserID, p.IsAdmin, WorkItemCreate{Entrypoint: "intake_draft", Status: "needs_triage", ProjectID: &draft.ProjectID, Title: brief.Title, Description: brief.Description, Type: brief.Type, Priority: brief.Priority, AcceptanceCriteria: brief.Acceptance, ExecutionConstraints: constraints, Clarifications: brief.Questions, ParentID: brief.Parent, OwnerID: brief.Owner, Labels: brief.Labels})
	}
	if err != nil {
		return "", err
	}
	if !updating {
		if err = extraAssignedComponents(ctx, tx, draft.ProjectID, item.ID, brief.Components); err != nil {
			return "", err
		}
	}
	if err = EnsureWorkItemAccess(ctx, tx, p.UserID, p.IsAdmin, item, authz.ActionEdit); err != nil {
		return "", err
	}
	if err = s.applyExtraIntakeSpecs(ctx, tx, p, item, draft, revision, brief.Specs); err != nil {
		return "", err
	}
	source, _ := payload["source"].(map[string]any)
	sourceType := extraDraftText(source["type"])
	if sourceType == "" {
		sourceType = "manual"
	}
	if _, err = tx.Exec(ctx, `INSERT INTO intake_sources(id,work_item_id,source_type,raw_text,source_url,source_reference,created_by_id) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4,$5,$6::uuid)`, item.ID, sourceType, extraDraftText(payload["raw_text"]), source["url"], source["reference"], p.UserID); err != nil {
		return "", err
	}
	_, err = tx.Exec(ctx, `UPDATE ai_drafts SET source_ref=$2 WHERE id=$1::uuid`, draft.ID, "work_item:"+item.ID)
	return item.ID, err
}

func extraOptionalText(value *string) any {
	if value == nil {
		return nil
	}
	return *value
}

func extraIntakeConstraints(payload map[string]any) *string {
	sections := []string{}
	for _, section := range []struct{ key, title string }{{"scope", "范围"}, {"non_goals", "非目标"}, {"clarification_questions", "澄清"}} {
		lines := []string{}
		for _, raw := range extraDraftRows(payload[section.key]) {
			text := extraDraftText(raw)
			if question, ok := raw.(map[string]any); ok && section.key == "clarification_questions" {
				answer := extraDraftText(question["answer"])
				if answer == "" {
					answer = "未回答"
				}
				text = extraDraftText(question["question"]) + " 答：" + answer
			}
			lines = append(lines, "- "+text)
		}
		if len(lines) > 0 {
			sections = append(sections, section.title+"：\n"+strings.Join(lines, "\n"))
		}
	}
	return nullableString(strings.Join(sections, "\n\n"))
}

func (s *Store) applyExtraIntakeSpecs(ctx context.Context, tx pgx.Tx, p authz.Principal, item WorkItem, draft RefinementDraft, revision int, specs []ExtraSpecInput) error {
	operation := fmt.Sprintf("intake-%s-%d", draft.ID, revision)
	current, err := loadExtraSpecSet(ctx, tx, item, &operation)
	if err != nil {
		return err
	}
	existing := map[string]WikiObject{}
	incoming := map[string]bool{}
	for i := range specs {
		manual := "manual"
		specs[i].Method, specs[i].Auto = &manual, false
		if err = specs[i].validate(); err != nil {
			return err
		}
		if specs[i].RuleID != nil {
			incoming[*specs[i].RuleID] = true
		}
	}
	for _, rule := range current["specs"].([]WikiObject) {
		id := rule["rule_id"].(string)
		existing[id] = rule
		if incoming[id] {
			continue
		}
		var spec ExtraSpecInput
		if err = extraDraftDecode(rule, &spec); err != nil {
			return err
		}
		specs = append(specs, spec)
	}
	normalized := make([]map[string]any, 0, len(specs))
	for _, spec := range specs {
		normalized = append(normalized, map[string]any{"rule_id": spec.RuleID, "given_clause": spec.Given, "when_clause": spec.When, "then_clause": spec.Then, "assertion_type": spec.Type, "assertion_payload": spec.Payload, "auto_verifiable": spec.Auto, "verification_method": spec.Method})
	}
	hash, err := snapshotHash(map[string]any{"action": "replace", "expected_work_item_revision": item.Revision, "expected_rule_set_hash": current["rule_set_hash"], "specs": normalized})
	if err != nil {
		return err
	}
	changed, err := replaceExtraSpecRules(ctx, tx, item.ID, specs, existing)
	if err != nil {
		return err
	}
	if changed {
		before := item.Revision
		if err = tx.QueryRow(ctx, `UPDATE work_items SET revision=revision+1 WHERE id=$1::uuid RETURNING revision`, item.ID).Scan(&item.Revision); err != nil {
			return err
		}
		current, err = loadExtraSpecSet(ctx, tx, item, &operation)
		if err != nil {
			return err
		}
		if err = s.insertAudit(ctx, tx, p.UserID, "work_item.specs_replace", item.ID, auditPayload{Entrypoint: "intake_draft", FromStatus: &item.Status, ToStatus: &item.Status, BeforeRevision: &before, AfterRevision: &item.Revision, ChangedFields: []string{"executable_specs"}, Extra: map[string]any{"operation_id": operation, "rule_set_hash": current["rule_set_hash"], "rule_count": len(specs)}}); err != nil {
			return err
		}
	}
	_, err = tx.Exec(ctx, `INSERT INTO work_item_spec_operations(id,work_item_id,operation_id,request_hash,response_payload) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4::json)`, item.ID, operation, hash, current)
	return err
}
