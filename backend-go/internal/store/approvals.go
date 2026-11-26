package store

import (
	"context"
	"encoding/json"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

func approvalMissing() error { return RuleError{Status: 404, Detail: "ApprovalRequest 不存在"} }

func approvalResponse(raw json.RawMessage) (json.RawMessage, error) {
	var row map[string]json.RawMessage
	if err := json.Unmarshal(raw, &row); err != nil {
		return nil, err
	}
	for column, field := range map[string]string{"payload_json": "payload", "approval_manifest_json": "approval_manifest"} {
		var value string
		_ = json.Unmarshal(row[column], &value)
		delete(row, column)
		row[field] = nil
		data := strings.TrimSpace(value)
		if json.Valid([]byte(data)) && (strings.HasPrefix(data, "{") || (field == "payload" && strings.HasPrefix(data, "["))) {
			row[field] = json.RawMessage(data)
		}
	}
	return json.Marshal(row)
}

func approvalResult(raw json.RawMessage, err error) (json.RawMessage, error) {
	if err != nil {
		return nil, err
	}
	return approvalResponse(raw)
}

// ListApprovals lists approval requests visible to the caller.
func (s *Store) ListApprovals(ctx context.Context, project, status *string) ([]json.RawMessage, error) {
	rows, err := s.pool.Query(ctx, `SELECT row_to_json(a) FROM approval_requests a WHERE ($1::uuid IS NULL OR project_id=$1) AND ($2::text IS NULL OR status=$2) ORDER BY created_at DESC,id DESC LIMIT 1000`, project, status)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, func(row pgx.CollectableRow) (json.RawMessage, error) {
		var raw json.RawMessage
		err := row.Scan(&raw)
		return approvalResult(raw, err)
	})
}

// ApprovalByID retrieves an approval request after checking caller access.
func (s *Store) ApprovalByID(ctx context.Context, id string) (json.RawMessage, error) {
	return approvalResult(processRow(s.pool.QueryRow(ctx, `SELECT row_to_json(a) FROM approval_requests a WHERE id=$1::uuid`, id), approvalMissing))
}

// CreateApproval creates an approval request for the caller.
func (s *Store) CreateApproval(ctx context.Context, requester string, data map[string]any) (json.RawMessage, error) {
	return approvalResult(processRow(s.pool.QueryRow(ctx, `WITH a AS (INSERT INTO approval_requests (id,project_id,entity_type,entity_id,title,description,status,requester_id,approver_id) SELECT gen_random_uuid(),project_id,coalesce(entity_type,'custom'),entity_id,title,description,'pending',$1::uuid,approver_id FROM jsonb_populate_record(NULL::approval_requests,$2::jsonb) RETURNING *) SELECT row_to_json(a) FROM a`, requester, data), approvalMissing))
}

// UpdateApproval updates an approval request subject to its state and caller permissions.
func (s *Store) UpdateApproval(ctx context.Context, id string, data map[string]any) (json.RawMessage, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	if data["status"] != nil {
		var managed bool
		err = tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM agent_runs r WHERE r.id=a.entity_id AND r.approval_request_id=a.id) FROM approval_requests a WHERE a.id=$1::uuid AND a.entity_type='custom' FOR UPDATE`, id).Scan(&managed)
		if err != nil && err != pgx.ErrNoRows {
			return nil, err
		}
		if managed {
			return nil, RuleError{Status: 409, Detail: "Agent 受管审批必须通过决策接口批准或拒绝"}
		}
	}
	result, err := approvalResult(processRow(tx.QueryRow(ctx, `WITH u AS (UPDATE approval_requests a SET (title,description,status,approver_id,decision_notes,ai_review,updated_at) =
 (SELECT v.title,v.description,v.status,v.approver_id,v.decision_notes,v.ai_review,CASE WHEN v IS DISTINCT FROM a THEN now() ELSE a.updated_at END FROM jsonb_populate_record(a,$2::jsonb) v) WHERE a.id=$1::uuid RETURNING *) SELECT row_to_json(u) FROM u`, id, data), approvalMissing))
	if err != nil {
		return nil, err
	}
	return result, tx.Commit(ctx)
}

// DeleteApproval removes an approval request subject to the applicable state and access checks.
func (s *Store) DeleteApproval(ctx context.Context, id string) error {
	tag, err := s.pool.Exec(ctx, `DELETE FROM approval_requests WHERE id=$1::uuid`, id)
	if err == nil && tag.RowsAffected() == 0 {
		return approvalMissing()
	}
	return err
}

func approvalReviewBlocks(raw *string) bool {
	if raw == nil {
		return false
	}
	var p map[string]any
	if json.Unmarshal([]byte(*raw), &p) != nil {
		return false
	}
	if p["tool"] == "open_pr" && (p["review_status"] != "completed" || p["coverage_status"] != "complete") {
		return true
	}
	switch p["review_status"] {
	case "incomplete", "partial", "failed":
		return true
	}
	switch p["coverage_status"] {
	case "partial", "incomplete":
		return true
	}
	if p["blocking"] == true {
		return true
	}
	findings, _ := p["findings"].([]any)
	for _, raw := range findings {
		if finding, ok := raw.(map[string]any); ok && finding["severity"] == "error" {
			return true
		}
	}
	return false
}

// DecideApproval records an approval decision in a transaction and binds managed actions to the approved manifest.
func (s *Store) DecideApproval(ctx context.Context, id, actor string, principal authz.Principal, status, notes, override string) (json.RawMessage, error) {
	if status != "approved" && status != "rejected" && status != "cancelled" {
		return nil, RuleError{Status: 400, Detail: "审批决策状态无效"}
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	var current, project, entity string
	var entityID, payload, description, storedManifest, storedHash *string
	err = tx.QueryRow(ctx, `SELECT status,project_id::text,entity_type,entity_id::text,payload_json,description,approval_manifest_json,approval_manifest_hash FROM approval_requests WHERE id=$1::uuid FOR UPDATE`, id).Scan(&current, &project, &entity, &entityID, &payload, &description, &storedManifest, &storedHash)
	if err == pgx.ErrNoRows {
		return nil, approvalMissing()
	}
	if err != nil {
		return nil, err
	}
	if current == "pending" {
		override = strings.TrimSpace(override)
		notes = strings.TrimSpace(notes)
		if status == "approved" && approvalReviewBlocks(payload) && override == "" {
			return nil, RuleError{Status: 409, Detail: "审查未完成或存在阻塞发现；人工批准必须填写风险例外原因"}
		}
		if override != "" {
			if notes != "" {
				notes += "\n"
			}
			notes += "风险例外原因：" + override
		}
		decided := time.Now().UTC().Truncate(time.Microsecond)
		var finalManifest, finalHash *string
		var run *approvalManagedRun
		if status == "approved" && entity == "custom" && entityID != nil {
			run, finalManifest, finalHash, err = prepareApprovalManifest(ctx, tx, id, *entityID, project, actor, decided, payload, storedManifest, storedHash)
			if err != nil {
				return nil, err
			}
		}
		if err = EnsureWorkflowTransitionTx(ctx, tx, principal, &project, "approval", &current, status); err != nil {
			return nil, err
		}
		if _, err = tx.Exec(ctx, `UPDATE approval_requests SET status=$2,approver_id=$3::uuid,decision_notes=nullif($4,''),decided_at=$5,updated_at=now(),approval_manifest_json=coalesce($6,approval_manifest_json),approval_manifest_hash=coalesce($7,approval_manifest_hash) WHERE id=$1::uuid`, id, status, actor, notes, decided, finalManifest, finalHash); err != nil {
			return nil, err
		}
		if _, err = s.TriggerAutomationsTx(ctx, tx, project, "approval_decided", "approval:"+id+":"+current+"->"+status, &actor); err != nil {
			return nil, err
		}
		if run != nil {
			if err = enqueueApprovalResume(ctx, tx, run, id, project, actor, decided, payload, description); err != nil {
				return nil, err
			}
		}
	}
	result, err := approvalResult(processRow(tx.QueryRow(ctx, `SELECT row_to_json(a) FROM approval_requests a WHERE id=$1::uuid`, id), approvalMissing))
	if err != nil {
		return nil, err
	}
	return result, tx.Commit(ctx)
}
