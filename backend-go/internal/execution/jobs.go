// Package execution consumes supported durable system jobs with fenced leases.
package execution

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/woyin/RDTools/backend-go/internal/scheduler"
	"time"
)

var (
	ErrLease       = errors.New("execution lease lost")
	ErrCancelled   = errors.New("execution cancellation requested")
	ErrUnsupported = errors.New("unsupported execution task")
)

const supportedSQL = `j.action='scheduled_task' AND j.lineage_status='system' AND j.agent_run_id IS NULL AND j.coding_run_id IS NULL AND j.payload->>'kind' IN ('daily_snapshot','ai_health','workspace_sweep','ai_automation','anomaly_scan')`

// Lease identifies a job claim by job ID, token, and owner.
type Lease struct{ JobID, Token, Owner string }

// Job carries the queued action and payload together with its claimed attempt.
type Job struct {
	ID, ProjectID, Key, Action, Status string
	Payload                            json.RawMessage
	Attempt                            int
	Lease                              Lease
}

// SupportedKinds returns the scheduled job kinds handled by the worker.
func SupportedKinds() []string {
	return []string{scheduler.DailySnapshot, scheduler.AIHealth, scheduler.WorkspaceSweep, scheduler.AIAutomation, scheduler.AnomalyScan}
}
func audit(ctx context.Context, tx pgx.Tx, id, action string, details any) error {
	raw, e := json.Marshal(details)
	if e != nil {
		return e
	}
	_, e = tx.Exec(ctx, `INSERT INTO audit_logs(id,action,entity_type,entity_id,changes,created_at) VALUES(gen_random_uuid(),$1,'execution_job',$2,$3,now())`, action, id, string(raw))
	return e
}

// ClaimTx serializes a worker's concurrency cap, skips locked candidates and
// projects, and creates exactly one append-only attempt under a fresh token.
func ClaimTx(ctx context.Context, tx pgx.Tx, worker string, lease time.Duration, maxConcurrent int) (*Job, error) {
	return claimTxSupported(ctx, tx, worker, lease, maxConcurrent, supportedSQL, nil)
}

// claimTxSupported selects and leases an eligible job under the supplied predicate and concurrency limit.
func claimTxSupported(ctx context.Context, tx pgx.Tx, worker string, lease time.Duration, maxConcurrent int, predicate string, args []any) (*Job, error) {
	if worker == "" || lease <= 0 || maxConcurrent <= 0 {
		return nil, errors.New("invalid claim limits")
	}
	var locked bool
	if e := tx.QueryRow(ctx, "SELECT pg_try_advisory_xact_lock(hashtextextended($1,93017))", worker).Scan(&locked); e != nil {
		return nil, e
	}
	if !locked {
		return nil, nil
	}
	var active int
	if e := tx.QueryRow(ctx, `SELECT count(*) FROM execution_jobs WHERE lease_owner=$1 AND status IN('leased','running')`, worker).Scan(&active); e != nil {
		return nil, e
	}
	if active >= maxConcurrent {
		return nil, nil
	}
	var job Job
	e := tx.QueryRow(ctx, `SELECT j.id::text,j.project_id::text,coalesce(j.idempotency_key,''),j.action,j.payload,j.attempt_count FROM execution_jobs j JOIN projects p ON p.id=j.project_id WHERE `+predicate+` AND j.status='pending' AND NOT j.cancel_requested AND j.available_at<=clock_timestamp() AND NOT EXISTS(SELECT 1 FROM execution_jobs busy WHERE busy.project_id=j.project_id AND busy.status IN('leased','running')) ORDER BY j.available_at,j.id LIMIT 1 FOR UPDATE OF j,p SKIP LOCKED`, args...).Scan(&job.ID, &job.ProjectID, &job.Key, &job.Action, &job.Payload, &job.Attempt)
	if e == pgx.ErrNoRows {
		// Keep the project row lock in the scoped claim. Projectless jobs have
		// no shared project lock and are fenced by their own execution lease.
		e = tx.QueryRow(ctx, `SELECT j.id::text,coalesce(j.idempotency_key,''),j.action,j.payload,j.attempt_count FROM execution_jobs j WHERE j.project_id IS NULL AND j.action='agent_run' AND `+predicate+` AND j.status='pending' AND NOT j.cancel_requested AND j.available_at<=clock_timestamp() ORDER BY j.available_at,j.id LIMIT 1 FOR UPDATE OF j SKIP LOCKED`, args...).Scan(&job.ID, &job.Key, &job.Action, &job.Payload, &job.Attempt)
	}
	if e == pgx.ErrNoRows {
		return nil, nil
	}
	if e != nil {
		return nil, e
	}
	if e = tx.QueryRow(ctx, `SELECT count(*) FROM execution_jobs WHERE project_id=nullif($1,'')::uuid AND status IN('leased','running')`, job.ProjectID).Scan(&active); e != nil {
		return nil, e
	}
	if active > 0 {
		return nil, nil
	}
	e = tx.QueryRow(ctx, `UPDATE execution_jobs SET status='leased',lease_owner=$2,lease_token=gen_random_uuid(),lease_expires_at=clock_timestamp()+$3*interval '1 second',attempt_count=attempt_count+1,updated_at=now() WHERE id=$1::uuid RETURNING lease_token::text,attempt_count`, job.ID, worker, lease.Seconds()).Scan(&job.Lease.Token, &job.Attempt)
	if e != nil {
		return nil, e
	}
	job.Lease.JobID = job.ID
	job.Lease.Owner = worker
	job.Status = "leased"
	if _, e = tx.Exec(ctx, `INSERT INTO execution_attempts(id,job_id,attempt,lease_token,lease_owner,status,started_at,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2,$3::uuid,$4,'leased',clock_timestamp(),now(),now())`, job.ID, job.Attempt, job.Lease.Token, worker); e != nil {
		return nil, e
	}
	if e = audit(ctx, tx, job.ID, "execution_claimed", map[string]any{"attempt": job.Attempt, "worker": worker}); e != nil {
		return nil, e
	}
	return &job, nil
}

// Claim leases a supported job within the concurrency limit and commits the claim.
func Claim(ctx context.Context, pool *pgxpool.Pool, worker string, lease time.Duration, maxConcurrent int) (*Job, error) {
	tx, e := pool.Begin(ctx)
	if e != nil {
		return nil, e
	}
	defer tx.Rollback(ctx)
	job, e := ClaimTx(ctx, tx, worker, lease, maxConcurrent)
	if e != nil {
		return nil, e
	}
	return job, tx.Commit(ctx)
}

// EnsureLease checks ownership, expiry, and cancellation, optionally locking the job row.
func EnsureLease(ctx context.Context, tx pgx.Tx, l Lease, lock bool) error {
	sql := `SELECT cancel_requested,lease_expires_at>clock_timestamp() AND status IN('leased','running') FROM execution_jobs WHERE id=$1::uuid AND lease_token=$2::uuid AND lease_owner=$3`
	if lock {
		sql += " FOR UPDATE"
	}
	var cancelled, live bool
	e := tx.QueryRow(ctx, sql, l.JobID, l.Token, l.Owner).Scan(&cancelled, &live)
	if e == pgx.ErrNoRows {
		return ErrLease
	}
	if e != nil {
		return e
	}
	if !live {
		return ErrLease
	}
	if cancelled {
		return ErrCancelled
	}
	return nil
}

// Heartbeat extends a live lease and reports whether it updated the job row.
func Heartbeat(ctx context.Context, pool *pgxpool.Pool, l Lease, extend time.Duration) (bool, error) {
	if extend <= 0 {
		return false, errors.New("heartbeat duration must be positive")
	}
	tag, e := pool.Exec(ctx, `UPDATE execution_jobs SET lease_expires_at=clock_timestamp()+$4*interval '1 second',updated_at=now() WHERE id=$1::uuid AND lease_token=$2::uuid AND lease_owner=$3 AND lease_expires_at>clock_timestamp() AND status IN('leased','running')`, l.JobID, l.Token, l.Owner, extend.Seconds())
	return tag.RowsAffected() == 1, e
}

// MarkRunningTx moves a leased job and its attempt to running inside tx.
func MarkRunningTx(ctx context.Context, tx pgx.Tx, l Lease) error {
	if e := EnsureLease(ctx, tx, l, true); e != nil {
		return e
	}
	if _, e := tx.Exec(ctx, `UPDATE execution_jobs SET status='running',updated_at=now() WHERE id=$1::uuid`, l.JobID); e != nil {
		return e
	}
	tag, e := tx.Exec(ctx, `UPDATE execution_attempts SET status='running',updated_at=now() WHERE job_id=$1::uuid AND lease_token=$2::uuid AND finished_at IS NULL`, l.JobID, l.Token)
	if e != nil {
		return e
	}
	if tag.RowsAffected() != 1 {
		return errors.New("missing current attempt")
	}
	return nil
}

// CompleteTx records a terminal outcome for the fenced job and attempt within tx.
func CompleteTx(ctx context.Context, tx pgx.Tx, l Lease, outcome, code, detail string) error {
	if outcome != "succeeded" && outcome != "failed" && outcome != "cancelled" {
		return fmt.Errorf("unsupported completion outcome %s", outcome)
	}
	e := EnsureLease(ctx, tx, l, true)
	if e != nil && !(outcome == "cancelled" && errors.Is(e, ErrCancelled)) {
		return e
	}
	if _, e = tx.Exec(ctx, `UPDATE execution_jobs SET status=$2::text,error_code=nullif($3,''),error_detail=nullif($4,''),finished_cancel=CASE WHEN $2::text='cancelled' THEN clock_timestamp() ELSE NULL END,updated_at=now() WHERE id=$1::uuid`, l.JobID, outcome, code, detail); e != nil {
		return e
	}
	tag, e := tx.Exec(ctx, `UPDATE execution_attempts SET status=$3,error_code=nullif($4,''),error_detail=nullif($5,''),finished_at=clock_timestamp(),updated_at=now() WHERE job_id=$1::uuid AND lease_token=$2::uuid AND finished_at IS NULL`, l.JobID, l.Token, outcome, code, detail)
	if e != nil {
		return e
	}
	if tag.RowsAffected() != 1 {
		return errors.New("missing open attempt at completion")
	}
	return audit(ctx, tx, l.JobID, "execution_"+outcome, map[string]any{"code": code})
}

// Unsupported leaves pending legacy, agent, approval and unimplemented system
// jobs untouched, and exposes counts for operator reporting.
func Unsupported(ctx context.Context, pool *pgxpool.Pool) (map[string]int, error) {
	rows, e := pool.Query(ctx, `SELECT j.action||':'||coalesce(j.payload->>'kind','unknown'),count(*) FROM execution_jobs j WHERE j.status='pending' AND NOT coalesce((`+supportedSQL+`),false) GROUP BY 1`)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	out := map[string]int{}
	for rows.Next() {
		var key string
		var n int
		if e = rows.Scan(&key, &n); e != nil {
			return nil, e
		}
		out[key] = n
	}
	return out, rows.Err()
}
