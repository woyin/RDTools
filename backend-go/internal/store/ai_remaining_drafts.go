package store

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

const ProjectReportDraftKind = "project_report"

func insertCoreAIDraft(ctx context.Context, q Querier, draft RefinementDraft) (RefinementDraft, error) {
	var id string
	err := q.QueryRow(ctx, `INSERT INTO ai_drafts (id,project_id,created_by,kind,payload_schema_version,payload,revision,source_ref,source_hash,generation_mode,generation_model,prompt_version,status) VALUES (gen_random_uuid(),$1::uuid,$2::uuid,$3,1,$4::json,1,$5,$6,$7,$8,$9,'pending') RETURNING id::text`, draft.ProjectID, draft.CreatedBy, draft.Kind, draft.Payload, draft.SourceRef, draft.SourceHash, draft.GenerationMode, draft.GenerationModel, draft.PromptVersion).Scan(&id)
	if err != nil {
		return RefinementDraft{}, err
	}
	return scanAIDraftRow(q.QueryRow(ctx, aiDraftSelect+` WHERE id=$1::uuid`, id))
}

// ListCoreAIDrafts lists drafts of the requested kind after checking project access.
func (s *Store) ListCoreAIDrafts(ctx context.Context, p authz.Principal, project, kind, resource string) ([]RefinementDraft, error) {
	if project != "" {
		if err := authz.EnsureProjectPermission(ctx, s.pool, p, &project, resource, authz.ActionView); err != nil {
			return nil, err
		}
		if err := s.ensureOrgProject(ctx, p, project); err != nil {
			return nil, err
		}
	}
	rows, err := s.pool.Query(ctx, aiDraftSelect+` WHERE kind=$1 AND status='pending' AND (nullif($2,'') IS NULL OR project_id=nullif($2,'')::uuid) ORDER BY created_at DESC,id DESC`, kind, project)
	if err != nil {
		return nil, err
	}
	drafts := []RefinementDraft{}
	for rows.Next() {
		draft, err := scanAIDraftRow(rows)
		if err != nil {
			rows.Close()
			return nil, err
		}
		drafts = append(drafts, draft)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return nil, err
	}
	if project != "" {
		if kind == SDLCDraftKind {
			drafts = drafts[:min(len(drafts), 50)]
		}
		return drafts, nil
	}
	visible := []RefinementDraft{}
	for _, draft := range drafts {
		err := authz.EnsureProjectPermission(ctx, s.pool, p, &draft.ProjectID, resource, authz.ActionView)
		if err == nil {
			// A strict organization hides drafts of another tenant's project
			// even when the caller holds a role on that project.
			if orgErr := s.ensureOrgProject(ctx, p, draft.ProjectID); orgErr != nil {
				if errors.Is(orgErr, ErrNotFound) {
					continue
				}
				return nil, orgErr
			}
			visible = append(visible, draft)
		} else if !errors.Is(err, authz.ErrNotProjectMember) && !errors.Is(err, authz.ErrPermissionDenied) {
			return nil, err
		}
		if len(visible) == 50 {
			break
		}
	}
	return visible, nil
}

func reviseCoreAIDraft(ctx context.Context, tx pgx.Tx, draft RefinementDraft, payload any) (RefinementDraft, error) {
	raw, err := json.Marshal(payload)
	if err != nil {
		return RefinementDraft{}, err
	}
	if _, err := tx.Exec(ctx, `UPDATE ai_drafts SET payload=$2::json,revision=revision+1,updated_at=now() WHERE id=$1::uuid`, draft.ID, raw); err != nil {
		return RefinementDraft{}, err
	}
	return scanAIDraftRow(tx.QueryRow(ctx, aiDraftSelect+` WHERE id=$1::uuid`, draft.ID))
}

func loadCoreDraft(ctx context.Context, q Querier, p authz.Principal, id, kind, resource, action string, lock bool) (RefinementDraft, error) {
	query := aiDraftSelect + ` WHERE id=$1::uuid AND kind=$2`
	if lock {
		query += ` FOR UPDATE`
	}
	draft, err := scanAIDraftRow(q.QueryRow(ctx, query, id, kind))
	if err != nil {
		return draft, err
	}
	if err = authz.EnsureProjectPermission(ctx, q, p, &draft.ProjectID, resource, action); err != nil {
		return draft, err
	}
	// A strict organization hides drafts of another tenant's project (and of
	// unattributed projects) even when the caller holds a role on that project.
	org, err := authz.OrganizationScope(ctx, q, p)
	if err != nil {
		return draft, err
	}
	return draft, ensureProjectInOrgQ(ctx, q, org, draft.ProjectID)
}

type coreDraftWriter func(context.Context, pgx.Tx, authz.Principal, RefinementDraft) ([]map[string]any, error)

// decideCoreDraft locks the draft, checks access and revision, and records the decision together with any published output.
func (s *Store) decideCoreDraft(ctx context.Context, p authz.Principal, id, kind, resource, action string, input DecisionInput, write coreDraftWriter, lookup func(context.Context, pgx.Tx, string) (string, error)) (DecisionOutcome, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return DecisionOutcome{}, err
	}
	defer tx.Rollback(ctx)
	draft, err := loadCoreDraft(ctx, tx, p, id, kind, resource, action, true)
	if err != nil {
		return DecisionOutcome{}, err
	}
	hash := decisionHash(id, input)
	if input.OperationID != "" {
		result, err := replayDraftReceipt(ctx, tx, id, input.OperationID, hash)
		if err != nil {
			return DecisionOutcome{}, err
		}
		if result != nil {
			for _, row := range result.Created {
				entity, err := lookup(ctx, tx, row["id"].(string))
				if err != nil {
					return DecisionOutcome{}, err
				}
				row["kind"] = entity
			}
			return *result, nil
		}
	}
	if draft.Status != "pending" || draft.Revision != input.ExpectedRevision {
		return DecisionOutcome{}, aiRefusal(http.StatusConflict, "草稿版本冲突或已处理")
	}
	created := []map[string]any{}
	next := "rejected"
	if input.Decision == "accept" {
		next = "accepted"
		created, err = write(ctx, tx, p, draft)
		if err != nil {
			return DecisionOutcome{}, err
		}
	}
	if _, err := tx.Exec(ctx, `UPDATE ai_drafts SET status=$2,decision_note=$3,revision=revision+1,updated_at=now() WHERE id=$1::uuid`, id, next, input.Note); err != nil {
		return DecisionOutcome{}, err
	}
	ids := make([]string, 0, len(created))
	for _, row := range created {
		ids = append(ids, row["id"].(string))
	}
	var receipt string
	err = tx.QueryRow(ctx, `INSERT INTO ai_draft_adoptions (id,draft_id,operation_id,request_hash,decision,decided_by,created_case_ids,feedback,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4,$5::uuid,$6::json,$7,now(),now()) RETURNING id::text`, id, nullableString(input.OperationID), hash, next == "accepted", p.UserID, ids, input.Note).Scan(&receipt)
	if err != nil {
		return DecisionOutcome{}, err
	}
	_, err = tx.Exec(ctx, `INSERT INTO ai_decision_events (id,subject_type,subject_id,project_id,decision,generation_batch_id,task_type,prompt_version,generated_at,user_id,note) VALUES(gen_random_uuid(),'ai_draft',$1::uuid,$2::uuid,$3,$1::uuid,$4,$5,$6,$7::uuid,$8)`, id, draft.ProjectID, next, draft.Kind, draft.PromptVersion, draft.CreatedAt, p.UserID, input.Note)
	if err != nil {
		return DecisionOutcome{}, err
	}
	if err := writeDraftDecisionAudit(ctx, tx, p, draft, input); err != nil {
		return DecisionOutcome{}, err
	}
	return DecisionOutcome{ReceiptID: receipt, Created: created}, tx.Commit(ctx)
}
