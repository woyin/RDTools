package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/jackc/pgx/v5"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// SweepStats counts the outcomes of one workspace sweep or deletion drain.
type SweepStats struct {
	AutoRejected  int `json:"auto_rejected"`
	TerminalSwept int `json:"terminal_swept"`
	DeletedDirs   int `json:"deleted_dirs"`
	MissingDirs   int `json:"missing_dirs"`
	Protected     int `json:"protected"`
	Unsafe        int `json:"unsafe"`
	DeleteErrors  int `json:"delete_errors"`
	PendingDirs   int `json:"pending_dirs"`
}

// SweepWorkspacesTx scopes every candidate to project and locks each run. A
// queued/recoverable execution job or any live attempt protects its workspace.
// This deliberately protects expired-but-recoverable jobs as well as live leases.
func (s *Store) SweepWorkspacesTx(ctx context.Context, tx pgx.Tx, project string, o MaintenanceOptions) (SweepStats, error) {
	return s.sweepWorkspacesTx(ctx, tx, project, o, nil)
}

// scheduledSweepRun is one agent run selected for workspace reclamation.
type scheduledSweepRun struct {
	id, status     string
	path, approval *string
}

// sweepWorkspacesTx reclaims workspaces of stale agent runs inside the
// caller's transaction tx and returns the counts. It validates the workspace
// root and TTLs, selects awaiting-approval runs older than ApprovalWindow and
// terminal runs older than TerminalWindow, row-locking them (FOR UPDATE SKIP
// LOCKED). Per run it locks bound execution jobs (FOR UPDATE NOWAIT) so claims
// cannot race. It only stages a durable workspace_delete_pending audit row;
// filesystem removal happens after commit in the drain step. The optional guard
// is called before staging and aborts the sweep on error.
func (s *Store) sweepWorkspacesTx(ctx context.Context, tx pgx.Tx, project string, o MaintenanceOptions, guard func() error) (SweepStats, error) {
	stats := SweepStats{}
	if o.WorkspaceRoot == "" || !filepath.IsAbs(o.WorkspaceRoot) || filepath.Clean(o.WorkspaceRoot) == string(filepath.Separator) {
		return stats, errors.New("workspace root must be an explicit absolute non-root directory")
	}
	if o.ApprovalWindow <= 0 || o.TerminalWindow <= 0 {
		return stats, errors.New("workspace TTLs must be positive")
	}
	if o.Now.IsZero() {
		o.Now = time.Now().UTC()
	}
	runs, e := scheduledSweepCandidates(ctx, tx, project, o)
	if e != nil {
		return stats, e
	}
	for _, r := range runs {
		if e = scheduledSweepRunTx(ctx, tx, project, o, r, guard, &stats); e != nil {
			return stats, e
		}
	}
	return stats, nil
}

// scheduledSweepCandidates selects and row-locks (FOR UPDATE SKIP LOCKED) the
// project's runs eligible for reclamation, ordered by id.
func scheduledSweepCandidates(ctx context.Context, tx pgx.Tx, project string, o MaintenanceOptions) ([]scheduledSweepRun, error) {
	rows, e := tx.Query(ctx, `SELECT id::text,status,workspace_path,approval_request_id::text FROM agent_runs r WHERE project_id=$1::uuid AND ((status='awaiting_approval' AND created_at<$2) OR (status IN('completed','failed','cancelled') AND finished_at<$3 AND workspace_path IS NOT NULL AND NOT EXISTS(SELECT 1 FROM approval_requests a WHERE a.id=r.approval_request_id AND a.status='pending'))) ORDER BY id FOR UPDATE SKIP LOCKED`, project, o.Now.UTC().Add(-o.ApprovalWindow), o.Now.UTC().Add(-o.TerminalWindow))
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	runs := []scheduledSweepRun{}
	for rows.Next() {
		var r scheduledSweepRun
		if e = rows.Scan(&r.id, &r.status, &r.path, &r.approval); e != nil {
			return nil, e
		}
		runs = append(runs, r)
	}
	return runs, rows.Err()
}

// scheduledWorkspaceJobsProtected row-locks (FOR UPDATE OF j NOWAIT) every
// execution job bound to the run or to workspace path, and reports whether any
// is pending, leased or running. Claims and recovery cannot change those jobs
// while the caller's transaction holds the locks.
func scheduledWorkspaceJobsProtected(ctx context.Context, tx pgx.Tx, runID string, path any) (bool, error) {
	jobs, e := tx.Query(ctx, `SELECT j.status FROM execution_jobs j WHERE j.agent_run_id=$1::uuid OR EXISTS(SELECT 1 FROM execution_attempts a WHERE a.job_id=j.id AND a.workspace_path=$2) ORDER BY j.id FOR UPDATE OF j NOWAIT`, runID, path)
	if e != nil {
		return false, e
	}
	defer jobs.Close()
	protected := false
	for jobs.Next() {
		var status string
		if e = jobs.Scan(&status); e != nil {
			return false, e
		}
		if status == "pending" || status == "leased" || status == "running" {
			protected = true
		}
	}
	return protected, jobs.Err()
}

// scheduledSweepRunTx reclaims one run: it records a protected run and stops;
// otherwise it auto-rejects a timed-out pending approval, fails the run, and
// stages the workspace deletion intent unless the path is missing or unsafe.
// All writes use the caller's transaction and update stats in place.
func scheduledSweepRunTx(ctx context.Context, tx pgx.Tx, project string, o MaintenanceOptions, r scheduledSweepRun, guard func() error, stats *SweepStats) error {
	// Lock bound jobs before consulting their state. Claims/recovery cannot
	// change them while this transaction reclaims their run's directory.
	protected, e := scheduledWorkspaceJobsProtected(ctx, tx, r.id, r.path)
	if e != nil {
		return e
	}
	if protected {
		stats.Protected++
		return sweepAudit(ctx, tx, r.id, "lease_protected", r.path)
	}
	if r.status == "awaiting_approval" {
		if r.approval != nil {
			tag, e := tx.Exec(ctx, `UPDATE approval_requests SET status='rejected',decision_notes=coalesce(decision_notes,'')||E'\n[自动] 审批窗口超时，系统自动驳回。',decided_at=$2,updated_at=now() WHERE id=$1::uuid AND project_id=$3::uuid AND status='pending'`, *r.approval, o.Now.UTC(), project)
			if e != nil {
				return e
			}
			stats.AutoRejected += int(tag.RowsAffected())
		}
		if _, e = tx.Exec(ctx, `UPDATE agent_runs SET status='failed',error_code='unknown',answer=coalesce(answer,'')||E'\n[自动] 审批窗口超时。',finished_at=coalesce(finished_at,$2),updated_at=now() WHERE id=$1::uuid`, r.id, o.Now.UTC()); e != nil {
			return e
		}
	}
	stats.TerminalSwept++
	if r.path == nil || *r.path == "" {
		return sweepAudit(ctx, tx, r.id, "no_workspace", r.path)
	}
	target, e := workspaceChild(o.WorkspaceRoot, *r.path, r.id)
	if e == nil {
		e = validateWorkspaceTarget(o.WorkspaceRoot, target)
	}
	if e != nil {
		stats.Unsafe++
		return sweepAudit(ctx, tx, r.id, "unsafe_path", r.path)
	}
	if guard != nil {
		if e = guard(); e != nil {
			return e
		}
	}
	// Only stage a durable deletion intent here. No filesystem effects occur
	// before this transaction (including the audit row) has committed.
	raw, e := json.Marshal(workspaceDeletion{ProjectID: project, RunID: r.id, Path: *r.path, Root: filepath.Clean(o.WorkspaceRoot), JobID: o.DeletionJobID, State: "pending"})
	if e != nil {
		return e
	}
	if _, e = tx.Exec(ctx, `INSERT INTO audit_logs(id,action,entity_type,entity_id,changes,created_at) SELECT gen_random_uuid(),'workspace_delete_pending','agent_run',$1::text,$2::text,now() WHERE NOT EXISTS(SELECT 1 FROM audit_logs WHERE action='workspace_delete_pending' AND entity_id=$1::text AND changes::jsonb->>'path'=$3::text AND changes::jsonb->>'root'=$4::text)`, r.id, string(raw), *r.path, filepath.Clean(o.WorkspaceRoot)); e != nil {
		return e
	}
	stats.PendingDirs++
	return nil
}
func sweepAudit(ctx context.Context, tx pgx.Tx, run, outcome string, path *string) error {
	raw, e := json.Marshal(map[string]any{"outcome": outcome, "workspace_path": path})
	if e != nil {
		return e
	}
	_, e = tx.Exec(ctx, `INSERT INTO audit_logs(id,user_id,action,entity_type,entity_id,changes,created_at) VALUES(gen_random_uuid(),NULL,'workspace_sweep','agent_run',$1,$2,now())`, run, string(raw))
	return e
}

// Only the direct run-<id> child may be removed. Never accept root itself,
// another run's directory, traversal or a symlink as the deletion target.
func workspaceChild(root, path, run string) (string, error) {
	root = filepath.Clean(root)
	if !filepath.IsAbs(path) {
		return "", errors.New("workspace path must be absolute")
	}
	relative, e := filepath.Rel(root, filepath.Clean(path))
	if e != nil || relative != "run-"+run || strings.Contains(relative, string(filepath.Separator)) {
		return "", fmt.Errorf("workspace is not this run's direct child")
	}
	return relative, nil
}
func validateWorkspaceTarget(root, child string) error {
	h, e := os.OpenRoot(root)
	if os.IsNotExist(e) {
		return nil
	}
	if e != nil {
		return e
	}
	defer h.Close()
	info, e := h.Lstat(child)
	if os.IsNotExist(e) {
		return nil
	}
	if e != nil {
		return e
	}
	if info.Mode()&os.ModeSymlink != 0 || !info.IsDir() {
		return errors.New("workspace is not a real directory")
	}
	return nil
}
func removeWorkspace(root, child string) (string, error) {
	handle, e := os.OpenRoot(root)
	if os.IsNotExist(e) {
		return "missing", nil
	}
	if e != nil {
		return "", e
	}
	defer handle.Close()
	info, e := handle.Lstat(child)
	if os.IsNotExist(e) {
		return "missing", nil
	}
	if e != nil {
		return "", e
	}
	if info.Mode()&os.ModeSymlink != 0 || !info.IsDir() {
		return "", errors.New("workspace is not a real directory")
	}
	if e = handle.RemoveAll(child); e != nil {
		return "", e
	}
	return "deleted", nil
}
