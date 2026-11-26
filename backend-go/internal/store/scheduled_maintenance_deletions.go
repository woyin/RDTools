package store

import (
	"context"
	"encoding/json"
	"errors"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"path/filepath"
)

// workspaceDeletion is the committed audit intent that authorizes removing one
// run workspace directory.
type workspaceDeletion struct {
	ProjectID string `json:"project_id"`
	RunID     string `json:"run_id"`
	Path      string `json:"path"`
	Root      string `json:"root"`
	JobID     string `json:"job_id"`
	State     string `json:"state"`
}

// DrainWorkspaceDeletions reads committed audit intents through a separate
// connection. Rolled-back/uncommitted intents cannot authorize deletion. An
// uncertain result commit leaves the original committed intent recoverable.
// The caller supplies the configured root; persisted data cannot select a new
// root. Each drain transaction locks the run and all referencing jobs.
func (s *Store) DrainWorkspaceDeletions(ctx context.Context, pool *pgxpool.Pool, project, root string, limit int) (SweepStats, error) {
	return s.drainWorkspaceDeletions(ctx, pool, project, root, limit, nil)
}

// DrainWorkspaceDeletionsForLease fences each deletion against a live worker.
// Every drain transaction first row-locks the owning execution job (FOR UPDATE),
// requires it to belong to project, and re-validates the lease with
// checkScheduledLease, so a lost or expired lease aborts before any deletion.
func (s *Store) DrainWorkspaceDeletionsForLease(ctx context.Context, pool *pgxpool.Pool, lease ScheduledLease, project, root string, limit int) (SweepStats, error) {
	return s.drainWorkspaceDeletions(ctx, pool, project, root, limit, func(tx pgx.Tx) error {
		var scope string
		if e := tx.QueryRow(ctx, `SELECT project_id::text FROM execution_jobs WHERE id=$1::uuid FOR UPDATE`, lease.JobID).Scan(&scope); e != nil {
			return e
		}
		if scope != project {
			return errors.New("deletion lease project mismatch")
		}
		return checkScheduledLease(ctx, tx, lease)
	})
}

// drainWorkspaceDeletions processes up to limit pending deletion intents, one
// transaction each, and returns running totals. Each transaction runs the
// optional guard first, then locks the oldest matching audit row (FOR UPDATE
// SKIP LOCKED), its agent run and the bound execution jobs (FOR UPDATE NOWAIT).
// The directory is removed only inside that transaction, which then clears the
// run workspace_path, marks the intent done and writes a sweep audit row. Any
// error rolls the transaction back and leaves the intent pending, so a failed
// commit can be retried. root must be an absolute path other than "/".
func (s *Store) drainWorkspaceDeletions(ctx context.Context, pool *pgxpool.Pool, project, root string, limit int, guard func(pgx.Tx) error) (SweepStats, error) {
	stats := SweepStats{}
	if !filepath.IsAbs(root) || filepath.Clean(root) == "/" || limit <= 0 {
		return stats, errors.New("invalid deletion root or batch")
	}
	for n := 0; n < limit; n++ {
		outcome, found, e := workspaceDeletionDrainOne(ctx, pool, project, root, guard)
		if e != nil || !found {
			return stats, e
		}
		if outcome == "missing" {
			stats.MissingDirs++
		} else {
			stats.DeletedDirs++
		}
	}
	return stats, nil
}

// workspaceDeletionDrainOne handles one pending deletion intent in its own
// transaction. found is false when no intent is pending. outcome is "deleted"
// or "missing". The transaction is rolled back on every error path.
func workspaceDeletionDrainOne(ctx context.Context, pool *pgxpool.Pool, project, root string, guard func(pgx.Tx) error) (outcome string, found bool, err error) {
	tx, e := pool.Begin(ctx)
	if e != nil {
		return "", false, e
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if guard != nil {
		if e = guard(tx); e != nil {
			return "", false, e
		}
	}
	var id string
	var raw []byte
	e = tx.QueryRow(ctx, `SELECT id::text,changes FROM audit_logs WHERE action='workspace_delete_pending' AND changes::jsonb->>'project_id'=$1 AND changes::jsonb->>'root'=$2 ORDER BY created_at,id LIMIT 1 FOR UPDATE SKIP LOCKED`, project, filepath.Clean(root)).Scan(&id, &raw)
	if e == pgx.ErrNoRows {
		return "", false, nil
	}
	if e != nil {
		return "", false, e
	}
	var d workspaceDeletion
	if e = json.Unmarshal(raw, &d); e != nil {
		return "", false, e
	}
	child, e := workspaceChild(root, d.Path, d.RunID)
	if e != nil || d.ProjectID != project || d.Root != filepath.Clean(root) {
		return "", false, errors.New("invalid committed workspace deletion")
	}
	path, e := workspaceDeletionLockRun(ctx, tx, project, d)
	if e != nil {
		return "", false, e
	}
	protected, e := scheduledWorkspaceJobsProtected(ctx, tx, d.RunID, d.Path)
	if e != nil {
		return "", false, e
	}
	if protected {
		return "", false, errors.New("workspace deletion protected by execution job")
	}
	if path == nil {
		return "", false, errors.New("workspace path cleared; pending deletion needs reconciliation")
	}
	outcome, e = removeWorkspace(root, child)
	if e != nil {
		return "", false, e
	}
	if _, e = tx.Exec(ctx, "UPDATE agent_runs SET workspace_path=NULL,updated_at=now() WHERE id=$1::uuid", d.RunID); e != nil {
		return "", false, e
	}
	if _, e = tx.Exec(ctx, `UPDATE audit_logs SET action='workspace_delete_done' WHERE id=$1::uuid`, id); e != nil {
		return "", false, e
	}
	if e = sweepAudit(ctx, tx, d.RunID, outcome, &d.Path); e != nil {
		return "", false, e
	}
	if e = tx.Commit(ctx); e != nil {
		return "", false, e
	}
	return outcome, true, nil
}

// workspaceDeletionLockRun row-locks the intent's agent run (FOR UPDATE) and
// returns its current workspace_path. It refuses deletion, preserving the
// directory, when an approval is still pending, the run is not terminal, or
// the stored path differs from the intent.
func workspaceDeletionLockRun(ctx context.Context, tx pgx.Tx, project string, d workspaceDeletion) (*string, error) {
	var status string
	var path *string
	var pending bool
	if e := tx.QueryRow(ctx, `SELECT status,workspace_path,EXISTS(SELECT 1 FROM approval_requests a WHERE a.id=r.approval_request_id AND a.status='pending') FROM agent_runs r WHERE id=$1::uuid AND project_id=$2::uuid FOR UPDATE`, d.RunID, project).Scan(&status, &path, &pending); e != nil {
		return nil, e
	}
	if pending || (status != "completed" && status != "failed" && status != "cancelled") || (path != nil && *path != d.Path) {
		return nil, errors.New("workspace deletion state changed; preserved")
	}
	return path, nil
}
