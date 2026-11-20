package store

import (
	"context"
	"encoding/json"
	"errors"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"path/filepath"
)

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
func (s *Store) drainWorkspaceDeletions(ctx context.Context, pool *pgxpool.Pool, project, root string, limit int, guard func(pgx.Tx) error) (SweepStats, error) {
	stats := SweepStats{}
	if !filepath.IsAbs(root) || filepath.Clean(root) == "/" || limit <= 0 {
		return stats, errors.New("invalid deletion root or batch")
	}
	for n := 0; n < limit; n++ {
		tx, e := pool.Begin(ctx)
		if e != nil {
			return stats, e
		}
		if guard != nil {
			if e = guard(tx); e != nil {
				tx.Rollback(ctx)
				return stats, e
			}
		}
		var id string
		var raw []byte
		e = tx.QueryRow(ctx, `SELECT id::text,changes FROM audit_logs WHERE action='workspace_delete_pending' AND changes::jsonb->>'project_id'=$1 AND changes::jsonb->>'root'=$2 ORDER BY created_at,id LIMIT 1 FOR UPDATE SKIP LOCKED`, project, filepath.Clean(root)).Scan(&id, &raw)
		if e == pgx.ErrNoRows {
			tx.Rollback(ctx)
			return stats, nil
		}
		if e != nil {
			tx.Rollback(ctx)
			return stats, e
		}
		var d workspaceDeletion
		if e = json.Unmarshal(raw, &d); e != nil {
			tx.Rollback(ctx)
			return stats, e
		}
		child, e := workspaceChild(root, d.Path, d.RunID)
		if e != nil || d.ProjectID != project || d.Root != filepath.Clean(root) {
			tx.Rollback(ctx)
			return stats, errors.New("invalid committed workspace deletion")
		}
		var status string
		var path *string
		var pending bool
		e = tx.QueryRow(ctx, `SELECT status,workspace_path,EXISTS(SELECT 1 FROM approval_requests a WHERE a.id=r.approval_request_id AND a.status='pending') FROM agent_runs r WHERE id=$1::uuid AND project_id=$2::uuid FOR UPDATE`, d.RunID, project).Scan(&status, &path, &pending)
		if e != nil {
			tx.Rollback(ctx)
			return stats, e
		}
		if pending || (status != "completed" && status != "failed" && status != "cancelled") || (path != nil && *path != d.Path) {
			tx.Rollback(ctx)
			return stats, errors.New("workspace deletion state changed; preserved")
		}
		rows, e := tx.Query(ctx, `SELECT j.status FROM execution_jobs j WHERE j.agent_run_id=$1::uuid OR EXISTS(SELECT 1 FROM execution_attempts a WHERE a.job_id=j.id AND a.workspace_path=$2) ORDER BY j.id FOR UPDATE OF j NOWAIT`, d.RunID, d.Path)
		if e != nil {
			tx.Rollback(ctx)
			return stats, e
		}
		protected := false
		for rows.Next() {
			var status string
			if e = rows.Scan(&status); e != nil {
				break
			}
			if status == "pending" || status == "leased" || status == "running" {
				protected = true
			}
		}
		rowErr := rows.Err()
		rows.Close()
		if e != nil || rowErr != nil {
			tx.Rollback(ctx)
			if e != nil {
				return stats, e
			}
			return stats, rowErr
		}
		if protected {
			tx.Rollback(ctx)
			return stats, errors.New("workspace deletion protected by execution job")
		}
		if path == nil {
			tx.Rollback(ctx)
			return stats, errors.New("workspace path cleared; pending deletion needs reconciliation")
		}
		outcome, e := removeWorkspace(root, child)
		if e != nil {
			tx.Rollback(ctx)
			return stats, e
		}
		if _, e = tx.Exec(ctx, "UPDATE agent_runs SET workspace_path=NULL,updated_at=now() WHERE id=$1::uuid", d.RunID); e != nil {
			tx.Rollback(ctx)
			return stats, e
		}
		if _, e = tx.Exec(ctx, `UPDATE audit_logs SET action='workspace_delete_done' WHERE id=$1::uuid`, id); e != nil {
			tx.Rollback(ctx)
			return stats, e
		}
		if e = sweepAudit(ctx, tx, d.RunID, outcome, &d.Path); e != nil {
			tx.Rollback(ctx)
			return stats, e
		}
		if e = tx.Commit(ctx); e != nil {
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
