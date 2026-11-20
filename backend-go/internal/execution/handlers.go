package execution

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/jackc/pgx/v5"
	"sort"
	"strings"
)

// HandlerKey selects an action, or one kind within scheduled_task.
type HandlerKey struct{ Action, Kind string }

// JobHandler owns domain checkpoints and terminal state. Execute must finish
// both the job and its attempt using the fenced transaction helpers. Business
// failures are persisted and return nil; infrastructure errors propagate.
// RecoverTx receives a locked expired job and must close the expired attempt
// and move the job to pending or a terminal state, preserving domain receipts.
// Registration is fixed before Run; callers must not mutate Handlers during Run.
type JobHandler interface {
	Validate(Job) error
	Execute(context.Context, Job) error
	RecoverTx(context.Context, pgx.Tx, Job) error
}

func (w *Worker) supported(offset int) (string, []any) {
	keys := make([]HandlerKey, 0, len(w.Options.Handlers))
	for key := range w.Options.Handlers {
		keys = append(keys, key)
	}
	sort.Slice(keys, func(i, j int) bool {
		if keys[i].Action != keys[j].Action {
			return keys[i].Action < keys[j].Action
		}
		return keys[i].Kind < keys[j].Kind
	})
	parts := []string{"(" + supportedSQL + ")"}
	args := []any{}
	for _, key := range keys {
		args = append(args, key.Action)
		part := fmt.Sprintf("j.action=$%d", offset+len(args))
		if key.Kind != "" {
			args = append(args, key.Kind)
			part += fmt.Sprintf(" AND j.payload->>'kind'=$%d", offset+len(args))
		}
		parts = append(parts, "("+part+")")
	}
	return "(" + strings.Join(parts, " OR ") + ")", args
}
func (w *Worker) handler(j Job) JobHandler {
	key := HandlerKey{Action: j.Action}
	if key.Action == "scheduled_task" {
		var payload struct {
			Kind string `json:"kind"`
		}
		if err := json.Unmarshal(j.Payload, &payload); err != nil {
			return nil
		}
		key.Kind = payload.Kind
	}
	return w.Options.Handlers[key]
}
func (w *Worker) executeHandler(ctx context.Context, j Job, h JobHandler) error {
	if err := h.Validate(j); err != nil {
		return err
	}
	if err := h.Execute(ctx, j); err != nil {
		return err
	}
	var finished bool
	err := w.Pool.QueryRow(ctx, `SELECT status IN('succeeded','failed','cancelled') AND NOT EXISTS(SELECT 1 FROM execution_attempts a WHERE a.job_id=j.id AND a.lease_token=j.lease_token AND a.finished_at IS NULL) FROM execution_jobs j WHERE id=$1::uuid AND lease_token=$2::uuid AND lease_owner=$3`, j.ID, j.Lease.Token, j.Lease.Owner).Scan(&finished)
	if err != nil {
		return err
	}
	if !finished {
		return errors.New("registered handler did not finish job and attempt")
	}
	return nil
}
func (w *Worker) recoverHandlers(ctx context.Context, tx pgx.Tx) error {
	if len(w.Options.Handlers) == 0 {
		return nil
	}
	predicate, args := w.supported(0)
	rows, err := tx.Query(ctx, `SELECT j.id::text,j.project_id::text,coalesce(j.idempotency_key,''),j.action,j.status,j.payload,j.attempt_count,j.lease_token::text,j.lease_owner FROM execution_jobs j WHERE `+predicate+` AND NOT (`+supportedSQL+`) AND j.status IN('leased','running') AND j.lease_expires_at<=clock_timestamp() ORDER BY j.lease_expires_at,j.id LIMIT 32 FOR UPDATE OF j SKIP LOCKED`, args...)
	if err != nil {
		return err
	}
	jobs := []Job{}
	for rows.Next() {
		var j Job
		var projectID *string
		if err := rows.Scan(&j.ID, &projectID, &j.Key, &j.Action, &j.Status, &j.Payload, &j.Attempt, &j.Lease.Token, &j.Lease.Owner); err != nil {
			rows.Close()
			return err
		}
		if projectID != nil {
			j.ProjectID = *projectID
		}
		j.Lease.JobID = j.ID
		jobs = append(jobs, j)
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return err
	}
	for _, j := range jobs {
		h := w.handler(j)
		if h == nil {
			return ErrUnsupported
		}
		if err := h.RecoverTx(ctx, tx, j); err != nil {
			return err
		}
		var recovered bool
		if err := tx.QueryRow(ctx, `SELECT status IN('pending','succeeded','failed','cancelled') AND NOT EXISTS(SELECT 1 FROM execution_attempts WHERE job_id=$1::uuid AND lease_token=$2::uuid AND finished_at IS NULL) FROM execution_jobs WHERE id=$1::uuid`, j.ID, j.Lease.Token).Scan(&recovered); err != nil {
			return err
		}
		if !recovered {
			return errors.New("registered handler did not recover expired attempt")
		}
	}
	return nil
}
