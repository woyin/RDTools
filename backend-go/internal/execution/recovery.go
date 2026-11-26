package execution

import (
	"context"
	"errors"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/scheduler"
	"time"
)

const MaxAttempts = 3
const MaxCumulative = time.Minute * 30
const DefaultBackoff = time.Second * 30

// Failure carries a stable execution error code and an optional underlying cause.
type Failure struct {
	Code  string
	Cause error
}

// Error returns the stable execution error code.
func (f *Failure) Error() string { return f.Code }

// Unwrap returns the underlying cause for error matching.
func (f *Failure) Unwrap() error { return f.Cause }

// FailureClass classifies an execution failure code for recovery decisions.
func FailureClass(code string) string {
	switch code {
	case "llm_unavailable", "tool_timeout", "provider_timeout", "sandbox_hiccup":
		return "transient"
	case "provider_auth", "permission_denied", "initiator_missing":
		return "permanent"
	}
	return "unknown"
}

// retryBudget treats unknown measured tokens as unknown, never zero. It
// preserves the Python task cost/attempt and per-project capacity gates.
func retryBudget(ctx context.Context, tx pgx.Tx, id, project string) (bool, error) {
	var seconds float64
	e := tx.QueryRow(ctx, `SELECT coalesce(sum(greatest(extract(epoch FROM(coalesce(finished_at,clock_timestamp())-started_at)),0)),0) FROM execution_attempts WHERE job_id=$1::uuid AND started_at IS NOT NULL`, id).Scan(&seconds)
	if e != nil {
		return false, e
	}
	if seconds >= MaxCumulative.Seconds() {
		return false, nil
	}
	var tokens int64
	var cost float64
	var unknown int
	e = tx.QueryRow(ctx, `SELECT coalesce(sum(total_tokens),0),coalesce(sum(cost_usd),0),count(*) FILTER(WHERE total_tokens IS NULL) FROM ai_usage_records WHERE job_id=$1::uuid OR run_id=$1::uuid`, id).Scan(&tokens, &cost, &unknown)
	if e != nil {
		return false, e
	}
	if unknown > 0 || cost >= 5 {
		return false, nil
	}
	var exceeds bool
	e = tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM executor_capacities WHERE project_id=$1::uuid AND capacity_kind='agent' AND token_budget>0 AND token_budget<=$2)`, project, tokens).Scan(&exceeds)
	return !exceeds, e
}
func closeExpiredAttempt(ctx context.Context, tx pgx.Tx, id, token, code, status string) error {
	tag, e := tx.Exec(ctx, `UPDATE execution_attempts SET status=$3,error_code=$4,finished_at=clock_timestamp(),updated_at=now() WHERE job_id=$1::uuid AND lease_token=$2::uuid AND finished_at IS NULL`, id, token, status, code)
	if e != nil {
		return e
	}
	if tag.RowsAffected() != 1 {
		return errors.New("expired job missing open attempt")
	}
	return nil
}

// RecoverTx only classifies supported scheduled tasks. Unknown effect-bearing
// agent/coding jobs remain untouched pending their checkpoint-aware executor.
func RecoverTx(ctx context.Context, tx pgx.Tx, limit int, backoff time.Duration) (int, error) {
	if limit <= 0 || backoff < 0 {
		return 0, errors.New("invalid recovery limits")
	}
	rows, e := tx.Query(ctx, `SELECT j.id::text,j.project_id::text,coalesce(j.idempotency_key,''),j.payload,j.attempt_count,j.lease_token::text,j.cancel_requested FROM execution_jobs j WHERE `+supportedSQL+` AND j.status IN('leased','running') AND j.lease_expires_at<=clock_timestamp() ORDER BY j.lease_expires_at,j.id LIMIT $1 FOR UPDATE OF j SKIP LOCKED`, limit)
	if e != nil {
		return 0, e
	}
	type expired struct {
		Job
		token  string
		cancel bool
	}
	jobs := []expired{}
	for rows.Next() {
		var j expired
		if e = rows.Scan(&j.ID, &j.ProjectID, &j.Key, &j.Payload, &j.Attempt, &j.token, &j.cancel); e != nil {
			rows.Close()
			return 0, e
		}
		jobs = append(jobs, j)
	}
	e = rows.Err()
	rows.Close()
	if e != nil {
		return 0, e
	}
	for _, j := range jobs {
		status, code := "pending", "lease_expired"
		if _, e = scheduler.Validate(j.ProjectID, j.Key, j.Payload); e != nil {
			status, code = "failed", "invalid_scheduled_task"
		} else if j.cancel {
			status, code = "cancelled", "cancelled"
		} else if j.Attempt >= MaxAttempts {
			status, code = "failed", "retry_exhausted"
		} else {
			ok, e := retryBudget(ctx, tx, j.ID, j.ProjectID)
			if e != nil {
				return 0, e
			}
			if !ok {
				status, code = "failed", "retry_exhausted"
			}
		}
		if e = syncAIAutomationRun(ctx, tx, j.ID, status, code); e != nil {
			return 0, e
		}
		attemptStatus := "failed"
		if status == "cancelled" {
			attemptStatus = "cancelled"
		}
		if e = closeExpiredAttempt(ctx, tx, j.ID, j.token, code, attemptStatus); e != nil {
			return 0, e
		}
		if _, e = tx.Exec(ctx, `UPDATE execution_jobs SET status=$2::text,error_code=CASE WHEN $2::text='pending' THEN NULL ELSE $3 END,error_detail=NULL,lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL,available_at=clock_timestamp()+$4*interval '1 second',finished_cancel=CASE WHEN $2::text='cancelled' THEN clock_timestamp() ELSE NULL END,updated_at=now() WHERE id=$1::uuid`, j.ID, status, code, backoff.Seconds()); e != nil {
			return 0, e
		}
		event := "execution_recovered"
		if status == "failed" {
			event = "execution_dead_letter"
		}
		if e = audit(ctx, tx, j.ID, event, map[string]any{"status": status, "code": code}); e != nil {
			return 0, e
		}
	}
	return len(jobs), nil
}

// RetryTx is an automatic bounded retry API, not an authorization-bypassing
// manual retry endpoint. Only transient failures of valid supported tasks pass.
func RetryTx(ctx context.Context, tx pgx.Tx, id string, backoff time.Duration) (bool, error) {
	if backoff < 0 {
		return false, errors.New("negative backoff")
	}
	var project, key, code string
	var raw []byte
	var attempt int
	e := tx.QueryRow(ctx, `SELECT j.project_id::text,coalesce(j.idempotency_key,''),coalesce(j.error_code,''),j.payload,j.attempt_count FROM execution_jobs j WHERE j.id=$1::uuid AND `+supportedSQL+` AND j.status='failed' AND NOT j.cancel_requested FOR UPDATE`, id).Scan(&project, &key, &code, &raw, &attempt)
	if e == pgx.ErrNoRows {
		return false, nil
	}
	if e != nil {
		return false, e
	}
	if FailureClass(code) != "transient" {
		return false, nil
	}
	if _, e = scheduler.Validate(project, key, raw); e != nil {
		return false, e
	}
	ok, e := retryBudget(ctx, tx, id, project)
	if e != nil {
		return false, e
	}
	if attempt >= MaxAttempts || !ok {
		if _, e = tx.Exec(ctx, "UPDATE execution_jobs SET error_code='retry_exhausted',error_detail=NULL WHERE id=$1::uuid", id); e != nil {
			return false, e
		}
		return false, audit(ctx, tx, id, "execution_dead_letter", map[string]string{"code": "retry_exhausted"})
	}
	if _, e = tx.Exec(ctx, `UPDATE execution_jobs SET status='pending',lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL,error_code=NULL,error_detail=NULL,available_at=clock_timestamp()+$2*interval '1 second',updated_at=now() WHERE id=$1::uuid`, id, backoff.Seconds()); e != nil {
		return false, e
	}
	return true, audit(ctx, tx, id, "execution_retry", map[string]int{"attempt": attempt})
}

// CancelTx is project scoped; authorization belongs to the calling endpoint.
// Unsupported actions are refused so bound business runs cannot be desynced.
func CancelTx(ctx context.Context, tx pgx.Tx, project, id string) (string, error) {
	var status string
	e := tx.QueryRow(ctx, `SELECT j.status FROM execution_jobs j WHERE j.id=$1::uuid AND j.project_id=$2::uuid AND `+supportedSQL+` FOR UPDATE`, id, project).Scan(&status)
	if e == pgx.ErrNoRows {
		return "", ErrUnsupported
	}
	if e != nil {
		return "", e
	}
	outcome := "cancel_requested"
	switch status {
	case "pending":
		status = "cancelled"
		outcome = "cancelled"
	case "leased", "running":
	case "cancelled":
		return "cancelled", nil
	default:
		return "already_terminal", nil
	}
	if _, e = tx.Exec(ctx, `UPDATE execution_jobs SET status=$2::text,cancel_requested=true,finished_cancel=CASE WHEN $2::text='cancelled' THEN clock_timestamp() ELSE NULL END,updated_at=now() WHERE id=$1::uuid`, id, status); e != nil {
		return "", e
	}
	if status == "cancelled" {
		if e = syncAIAutomationRun(ctx, tx, id, "cancelled", "cancelled"); e != nil {
			return "", e
		}
	}
	return outcome, audit(ctx, tx, id, "execution_"+outcome, nil)
}
