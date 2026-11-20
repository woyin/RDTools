package store

import (
	"context"
	"errors"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

func (s *Store) ReviewWorkItemIntakeDraft(ctx context.Context, p authz.Principal, id string, revision int, fields map[string]any, specs []ExtraSpecInput) (RefinementDraft, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return RefinementDraft{}, err
	}
	defer tx.Rollback(ctx)
	draft, err := scanAIDraftRow(tx.QueryRow(ctx, aiDraftSelect+` WHERE id=$1::uuid AND kind='intake' FOR UPDATE`, id))
	if errors.Is(err, ErrNotFound) {
		return draft, aiRefusal(404, "草稿不存在")
	}
	if err != nil {
		return draft, err
	}
	for _, action := range []string{authz.ActionView, authz.ActionEdit} {
		if err = authz.EnsureProjectPermission(ctx, tx, p, &draft.ProjectID, authz.ResourceWorkItems, action); err != nil {
			return draft, err
		}
	}
	if draft.Status != "pending" {
		return draft, aiRefusal(409, "草稿已决策，不能继续编辑")
	}
	if draft.Revision != revision {
		return draft, aiRefusal(409, "草稿版本已更新，请刷新后重试")
	}
	payload, err := draftPayloadMap(draft)
	if err != nil {
		return draft, err
	}
	origins := map[string]any{}
	if prior, ok := payload["executable_specs"].([]any); ok {
		for _, value := range prior {
			if rule, ok := value.(map[string]any); ok {
				if ruleID, ok := rule["rule_id"].(string); ok {
					origin := rule["origin"]
					if origin == nil {
						origin = "llm"
					}
					origins[ruleID] = origin
				}
			}
		}
	}
	proposals := make([]map[string]any, 0, len(specs))
	used := map[string]bool{}
	for _, spec := range specs {
		if err = spec.validate(); err != nil {
			return draft, err
		}
		var rule string
		if spec.RuleID != nil {
			rule = *spec.RuleID
		} else if err = tx.QueryRow(ctx, `SELECT gen_random_uuid()::text`).Scan(&rule); err != nil {
			return draft, err
		}
		if used[rule] {
			return draft, aiRefusal(422, "规则列表不能重复使用 rule_id")
		}
		used[rule] = true
		origin := origins[rule]
		if origin == nil {
			origin = "human"
		}
		proposals = append(proposals, map[string]any{"rule_id": rule, "given_clause": spec.Given, "when_clause": spec.When, "then_clause": spec.Then, "assertion_type": spec.Type, "assertion_payload": spec.Payload, "verification_method": "manual", "auto_verifiable": false, "origin": origin})
	}
	for _, field := range []string{"title", "description", "acceptance_criteria"} {
		value := fields[field]
		if ptr, ok := value.(*string); ok {
			value = nil
			if ptr != nil {
				value = *ptr
			}
		}
		if value != payload[field] {
			if provenance, ok := payload["provenance"].(map[string]any); ok {
				provenance["review_status"] = "human_edited"
				if criteria, ok := provenance["criteria"].([]any); ok {
					for _, entry := range criteria {
						if row, ok := entry.(map[string]any); ok {
							row["review_status"] = "human_edited"
						}
					}
				}
			}
			if generation, ok := payload["generation"].(map[string]any); ok {
				generation["review_status"] = "human_edited"
			}
			break
		}
	}
	for key, value := range fields {
		payload[key] = value
	}
	payload["executable_specs"], payload["reviewed_revision"] = proposals, revision+1
	if _, err = tx.Exec(ctx, `UPDATE ai_drafts SET payload=$2::json,payload_schema_version=2,revision=revision+1,updated_at=now() WHERE id=$1::uuid`, id, payload); err != nil {
		return draft, err
	}
	reviewed, err := scanAIDraftRow(tx.QueryRow(ctx, aiDraftSelect+` WHERE id=$1::uuid`, id))
	if err != nil {
		return draft, err
	}
	audit := auditPayload{Entrypoint: "intake_draft_review", FromStatus: &draft.Status, ToStatus: &reviewed.Status, BeforeRevision: &revision, AfterRevision: &reviewed.Revision, ChangedFields: []string{"reviewed_payload"}, Extra: map[string]any{"kind": draft.Kind, "source_revision": draft.SourceRevision, "reviewed_revision": reviewed.Revision}}
	if err = s.insertAudit(ctx, tx, p.UserID, "ai_draft.review_update", draft.ID, audit); err != nil {
		return draft, err
	}
	return reviewed, tx.Commit(ctx)
}
