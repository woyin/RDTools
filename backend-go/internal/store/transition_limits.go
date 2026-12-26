package store

import (
	"context"
	"errors"
	"fmt"
	"strings"

	"github.com/jackc/pgx/v5"
)

// AdmissionError is a business conflict, distinct from a stale revision.
type AdmissionError struct {
	detail, code                       string
	project, item, actor, target, gate string
	missing                            []string
}

// Error describes which admission requirement was not met.
func (e *AdmissionError) Error() string { return e.detail }

// Response preserves the text detail and adds stable routing data for clients.
func (e *AdmissionError) Response() map[string]any {
	code := e.code
	if e.gate != "" {
		code = e.gate
	}
	return map[string]any{"code": code, "detail": e.detail, "missing_clauses": append([]string{}, e.missing...), "project_id": e.project}
}

// Unwrap keeps bulk and MCP transition error handling compatible.
func (e *AdmissionError) Unwrap() error { return ErrInvalidTransition }

// A rejection must survive rollback, but must never commit unrelated edits.
// Release the transaction connection before requesting another from the pool.
func (s *Store) finishRejection(ctx context.Context, tx pgx.Tx, err error) error {
	var e *AdmissionError
	if !errors.As(err, &e) || e.gate == "" {
		return err
	}
	if rollbackErr := tx.Rollback(ctx); rollbackErr != nil {
		return rollbackErr
	}
	if _, eventErr := s.recordDoDGateEvent(ctx, e.project, e.item, e.gate, "blocked", e.missing, e.target, e.actor, ""); eventErr != nil {
		return eventErr
	}
	return err
}

// checkProjectEntry treats a new item or project transfer as an entry from
// outside every destination column. Evidence belongs to the source project.
func checkProjectEntry(ctx context.Context, tx pgx.Tx, project *string, status string) error {
	return checkAdmission(ctx, tx, WorkItem{ProjectID: project}, status, "", 0)
}

// checkAdmission enforces saved project policies inside the mutation transaction.
func checkAdmission(ctx context.Context, tx pgx.Tx, item WorkItem, next, actor string, guard int) error {
	if guard != item.Revision {
		return ErrRevisionConflict
	}
	if item.ProjectID == nil || item.Status == next {
		return nil
	}
	if err := checkHardWIP(ctx, tx, *item.ProjectID, item.Status, next); err != nil {
		return err
	}
	if !isStartTarget(next) && !isDoneTarget(next) {
		return nil
	}
	project := *item.ProjectID
	policy, err := scanProjectDoDPolicy(tx.QueryRow(ctx, `SELECT `+projectDoDPolicyColumns+` FROM project_dod_policies WHERE project_id=$1::uuid`, project))
	// Existing projects only enforce gates after a policy has been saved.
	if errors.Is(err, ErrNotFound) {
		return nil
	}
	if err != nil {
		return err
	}
	if item.ID == "" {
		if (isStartTarget(next) && policy.RequireSpecGateOnStart) || (isDoneTarget(next) && policy.EnforceOnDone && len(policy.EnabledClauses) > 0) {
			return &AdmissionError{code: "project_entry", detail: "请先将事项放入待办状态，再按目标项目要求补齐规格或 DoD 证据"}
		}
		return nil
	}
	var gate, label string
	var missing []string
	switch {
	case isStartTarget(next) && policy.RequireSpecGateOnStart:
		spec, err := loadSpecGate(ctx, tx, item.ID, project)
		if err != nil {
			return err
		}
		gate, label, missing = "spec_gate", "开始前请补齐规格", spec.MissingFields
	case isDoneTarget(next) && policy.EnforceOnDone:
		checks, err := loadDoDChecks(ctx, tx, item.ID)
		if err != nil {
			return err
		}
		gate, label, missing = "dod_gate", "完成前请通过 DoD 检查", missingDoDClauses(checks, policy.EnabledClauses)
	default:
		return nil
	}
	if len(missing) > 0 {
		return &AdmissionError{detail: label + "（" + strings.Join(missing, "、") + "）", project: project, item: item.ID, actor: actor, target: next, gate: gate, missing: missing}
	}
	_, err = insertGateEvent(ctx, tx, project, item.ID, gate, "passed", missing, next, actor, "")
	return err
}

// Match KanbanColumn.StatusKeys, including columns grouping several statuses.
const columnKeysSQL = `CASE WHEN jsonb_typeof(c.statuses::jsonb)='array' AND c.statuses::jsonb <> '[]'::jsonb
 THEN c.statuses::jsonb ELSE jsonb_build_array(c.status_key) END`

func checkHardWIP(ctx context.Context, tx pgx.Tx, project, from, next string) error {
	// Serialize admissions in a stable order. Count in a separate statement so
	// READ COMMITTED observes the previous lock holder's committed transition.
	rows, err := tx.Query(ctx, `SELECT c.name,c.wip_limit,ARRAY(SELECT jsonb_array_elements_text(`+columnKeysSQL+`))
 FROM kanban_columns c JOIN kanban_boards b ON b.id=c.board_id
 WHERE b.project_id=$1 AND b.is_active AND c.enforce_wip_hard AND c.wip_limit IS NOT NULL
 AND (`+columnKeysSQL+`) ? $2 AND NOT ((`+columnKeysSQL+`) ? $3)
 ORDER BY c.id FOR UPDATE OF c`, project, next, from)
	if err != nil {
		return err
	}
	type limit struct {
		Name string
		Max  int
		Keys []string
	}
	limits, err := pgx.CollectRows(rows, pgx.RowToStructByPos[limit])
	if err != nil {
		return err
	}
	for _, col := range limits {
		var active int
		if err := tx.QueryRow(ctx, `SELECT count(*) FROM work_items WHERE project_id=$1 AND status=ANY($2::text[])`, project, col.Keys).Scan(&active); err != nil {
			return err
		}
		if active >= col.Max {
			return &AdmissionError{code: "wip_limit", detail: fmt.Sprintf("看板列「%s」已达到 WIP 上限（%d/%d）", col.Name, active, col.Max)}
		}
	}
	return nil
}
