package store

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// ReviewWorkItemIntakeDraft replaces the reviewed fields and the executable specs
// of a pending intake draft. It locks the draft row with SELECT ... FOR UPDATE
// and requires view plus edit permission on the draft project. A decided draft
// or a stale revision returns 409 before any write. Origins of the stored rules
// are reused by rule_id, a spec without rule_id receives a fresh uuid, and a
// repeated rule_id returns 422. A changed title, description or criteria marks
// the payload provenance, its criteria and the generation record as
// human_edited. The update sets payload_schema_version 2, bumps revision once
// and appends one ai_draft review_update audit row in the same transaction.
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
	proposals, err := wiExtraIntakeProposals(ctx, tx, specs, wiExtraIntakeOrigins(payload))
	if err != nil {
		return draft, err
	}
	wiExtraMarkIntakeEdited(payload, fields)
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
	if err = s.wiExtraIntakeReviewAudit(ctx, tx, p.UserID, draft, reviewed, revision); err != nil {
		return draft, err
	}
	return reviewed, tx.Commit(ctx)
}

// wiExtraIntakeReviewAudit appends the ai_draft.review_update audit row inside
// the caller's transaction. The before revision is the revision the reviewer
// read, the after revision is the stored one.
func (s *Store) wiExtraIntakeReviewAudit(ctx context.Context, tx pgx.Tx, userID string, draft, reviewed RefinementDraft, revision int) error {
	audit := auditPayload{
		Entrypoint:     "intake_draft_review",
		FromStatus:     &draft.Status,
		ToStatus:       &reviewed.Status,
		BeforeRevision: &revision,
		AfterRevision:  &reviewed.Revision,
		ChangedFields:  []string{"reviewed_payload"},
		Extra:          map[string]any{"kind": draft.Kind, "source_revision": draft.SourceRevision, "reviewed_revision": reviewed.Revision},
	}
	return s.insertAudit(ctx, tx, userID, "ai_draft.review_update", draft.ID, audit)
}

// wiExtraIntakeOrigins indexes the origin of each stored executable spec by its
// rule id, defaulting a missing origin to "llm". It only reads payload.
func wiExtraIntakeOrigins(payload map[string]any) map[string]any {
	origins := map[string]any{}
	prior, ok := payload["executable_specs"].([]any)
	if !ok {
		return origins
	}
	for _, value := range prior {
		rule, ok := value.(map[string]any)
		if !ok {
			continue
		}
		ruleID, ok := rule["rule_id"].(string)
		if !ok {
			continue
		}
		origin := rule["origin"]
		if origin == nil {
			origin = "llm"
		}
		origins[ruleID] = origin
	}
	return origins
}

// wiExtraIntakeProposals validates the reviewed specs and renders them as payload
// proposals. A spec without rule_id receives a fresh uuid from the caller's
// transaction and a repeated rule_id returns 422. A reused rule keeps its stored
// origin, a new rule is marked "human". Every proposal is stored as a manual,
// non-auto-verifiable assertion.
func wiExtraIntakeProposals(ctx context.Context, tx pgx.Tx, specs []ExtraSpecInput, origins map[string]any) ([]map[string]any, error) {
	proposals := make([]map[string]any, 0, len(specs))
	used := map[string]bool{}
	for _, spec := range specs {
		if err := spec.validate(); err != nil {
			return nil, err
		}
		rule, err := wiExtraIntakeRuleID(ctx, tx, spec.RuleID)
		if err != nil {
			return nil, err
		}
		if used[rule] {
			return nil, aiRefusal(422, "规则列表不能重复使用 rule_id")
		}
		used[rule] = true
		origin := origins[rule]
		if origin == nil {
			origin = "human"
		}
		proposals = append(proposals, map[string]any{"rule_id": rule, "given_clause": spec.Given, "when_clause": spec.When, "then_clause": spec.Then, "assertion_type": spec.Type, "assertion_payload": spec.Payload, "verification_method": "manual", "auto_verifiable": false, "origin": origin})
	}
	return proposals, nil
}

// wiExtraIntakeRuleID returns the reviewed rule id, or a new uuid when the
// reviewer left it empty.
func wiExtraIntakeRuleID(ctx context.Context, tx pgx.Tx, ruleID *string) (string, error) {
	if ruleID != nil {
		return *ruleID, nil
	}
	var rule string
	err := tx.QueryRow(ctx, `SELECT gen_random_uuid()::text`).Scan(&rule)
	return rule, err
}

// wiExtraMarkIntakeEdited flags the payload provenance and generation record as
// human_edited when the reviewer changed the title, description or criteria. It
// only mutates payload.
func wiExtraMarkIntakeEdited(payload map[string]any, fields map[string]any) {
	for _, field := range []string{"title", "description", "acceptance_criteria"} {
		if wiExtraFieldValue(fields[field]) == payload[field] {
			continue
		}
		wiExtraMarkEdited(payload)
		return
	}
}

// wiExtraFieldValue unwraps an optional string field so an empty pointer compares
// as nil.
func wiExtraFieldValue(value any) any {
	ptr, ok := value.(*string)
	if !ok {
		return value
	}
	if ptr == nil {
		return nil
	}
	return *ptr
}

// wiExtraMarkEdited marks the payload provenance, each criterion entry and the
// generation record as human_edited.
func wiExtraMarkEdited(payload map[string]any) {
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
}
