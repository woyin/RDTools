package store

import (
	"context"
	"errors"
	"slices"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// ReviewWorkItemTriageDraft applies reviewer choices to a pending triage draft. It
// locks the draft row with SELECT ... FOR UPDATE, requires edit permission on the
// draft project, and rejects a decided draft or a stale revision with 409. A
// choice must reference a candidate of the payload: an owner from the
// recommendations, a component, parent or label from the option lists. An invalid
// choice returns 422 before any write. The update keeps the prior reason of each
// field and bumps revision once without an audit row.
func (s *Store) ReviewWorkItemTriageDraft(ctx context.Context, p authz.Principal, id string, revision int, choices map[string]any) (RefinementDraft, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return RefinementDraft{}, err
	}
	defer tx.Rollback(ctx)
	draft, err := scanAIDraftRow(tx.QueryRow(ctx, aiDraftSelect+` WHERE id=$1::uuid AND kind='work_item_triage' FOR UPDATE`, id))
	if errors.Is(err, ErrNotFound) {
		return draft, aiRefusal(404, "分诊草稿不存在")
	}
	if err != nil {
		return draft, err
	}
	if err = authz.EnsureProjectPermission(ctx, tx, p, &draft.ProjectID, authz.ResourceWorkItems, authz.ActionEdit); err != nil {
		return draft, err
	}
	if draft.Status != "pending" {
		return draft, aiRefusal(409, "草稿已决策，不能继续编辑")
	}
	payload, err := draftPayloadMap(draft)
	if err != nil {
		return draft, err
	}
	if err = applyTriageReviewChoices(payload, choices); err != nil {
		return draft, err
	}
	if draft.Revision != revision {
		return draft, aiRefusal(409, "草稿版本已更新，请刷新后重试")
	}
	if _, err = tx.Exec(ctx, `UPDATE ai_drafts SET payload=$2::json,revision=revision+1,updated_at=now() WHERE id=$1::uuid`, id, payload); err != nil {
		return draft, err
	}
	reviewed, err := scanAIDraftRow(tx.QueryRow(ctx, aiDraftSelect+` WHERE id=$1::uuid`, id))
	if err != nil {
		return draft, err
	}
	return reviewed, tx.Commit(ctx)
}

func triageCandidateIDs(value any, key string) map[string]bool {
	result := map[string]bool{}
	rows, _ := value.([]any)
	for _, entry := range rows {
		row, ok := entry.(map[string]any)
		if !ok {
			continue
		}
		if id, ok := row[key].(string); ok {
			result[id] = true
		}
	}
	return result
}

// applyTriageReviewChoices validates the reviewer choices against the payload
// candidates and writes them into the suggestions map. A nil value clears one
// field; label ids are deduplicated. A choice outside the candidates returns 422.
// It only mutates payload.
func applyTriageReviewChoices(payload, choices map[string]any) error {
	suggestions, _ := payload["suggestions"].(map[string]any)
	if suggestions == nil {
		suggestions = map[string]any{}
	}
	options, _ := payload["options"].(map[string]any)
	for _, field := range []string{"owner_id", "type", "priority", "component_id", "label_ids", "parent_id"} {
		value, present := choices[field]
		if !present {
			continue
		}
		switch field {
		case "owner_id":
			if value != nil && !triageCandidateIDs(payload["recommendations"], "user_id")[value.(string)] {
				return aiRefusal(422, "责任人必须从项目成员建议中选择")
			}
		case "component_id":
			ids := triageCandidateIDs(options["components"], "id")
			if len(ids) == 0 {
				return aiRefusal(422, "草稿不含组件候选，无法修改组件建议")
			}
			if value != nil && !ids[value.(string)] {
				return aiRefusal(422, "组件必须从项目已有组件中选择")
			}
		case "parent_id":
			if value != nil && !triageCandidateIDs(options["parents"], "id")[value.(string)] {
				return aiRefusal(422, "父级事项不在候选列表中")
			}
		case "label_ids":
			ids := triageCandidateIDs(options["labels"], "id")
			if len(ids) == 0 {
				return aiRefusal(422, "草稿不含标签候选，无法修改标签建议")
			}
			labels := []string{}
			for _, id := range value.([]string) {
				if !ids[id] {
					return aiRefusal(422, "标签必须从项目已有标签中选择")
				}
				if !slices.Contains(labels, id) {
					labels = append(labels, id)
				}
			}
			value = labels
		}
		reason := any("")
		if prior, ok := suggestions[field].(map[string]any); ok {
			if existing, present := prior["reason"]; present {
				reason = existing
			}
		}
		suggestions[field] = map[string]any{"value": value, "reason": reason}
	}
	payload["suggestions"] = suggestions
	return nil
}
