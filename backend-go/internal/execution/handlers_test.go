package execution

import (
	"context"
	"errors"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/woyin/RDTools/backend-go/internal/scheduler"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"testing"
	"time"
)

type registeredTestHandler struct {
	pool       *pgxpool.Pool
	empty      bool
	recoveries int
}

func (h *registeredTestHandler) Validate(j Job) error {
	if j.Action != "project_report_draft" {
		return ErrUnsupported
	}
	return nil
}
func (h *registeredTestHandler) Execute(ctx context.Context, j Job) error {
	if h.empty {
		return nil
	}
	tx, err := h.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	if err := MarkRunningTx(ctx, tx, j.Lease); err != nil {
		return err
	}
	if err := audit(ctx, tx, j.ID, "registered_effect", map[string]string{"project": j.ProjectID}); err != nil {
		return err
	}
	if err := CompleteTx(ctx, tx, j.Lease, "succeeded", "", ""); err != nil {
		return err
	}
	return tx.Commit(ctx)
}
func (h *registeredTestHandler) RecoverTx(ctx context.Context, tx pgx.Tx, j Job) error {
	h.recoveries++
	if err := closeExpiredAttempt(ctx, tx, j.ID, j.Lease.Token, "lease_expired", "failed"); err != nil {
		return err
	}
	_, err := tx.Exec(ctx, `UPDATE execution_jobs SET status='pending',lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL WHERE id=$1::uuid`, j.ID)
	return err
}
func TestRegisteredHandlerPG(t *testing.T) {
	p := database(t)
	ctx := context.Background()
	s, err := store.Open(ctx, p.Config().ConnString())
	if err != nil {
		t.Fatal(err)
	}
	defer s.Close()
	w := Worker{Pool: p, Store: s, Options: DefaultOptions("registered")}
	enqueue(t, p, project, scheduler.DailySnapshot, scheduler.Day(time.Now()))
	exec(t, p, `UPDATE execution_jobs SET action='project_report_draft'`)
	if n, err := w.PollOnce(ctx); n != 0 || err != nil {
		t.Fatalf("unregistered job claimed: %d %v", n, err)
	}
	h := &registeredTestHandler{pool: p}
	w.Options.Handlers = map[HandlerKey]JobHandler{{Action: "project_report_draft"}: h}
	if n, err := w.PollOnce(ctx); n != 1 || err != nil {
		t.Fatalf("registered job: %d %v", n, err)
	}
	count(t, p, `SELECT count(*) FROM audit_logs WHERE action='registered_effect'`, 1)
	count(t, p, `SELECT count(*) FROM execution_attempts WHERE status='succeeded' AND finished_at IS NOT NULL`, 1)
	enqueue(t, p, project, scheduler.DailySnapshot, scheduler.Day(time.Now()).AddDate(0, 0, 1))
	exec(t, p, `UPDATE execution_jobs SET action='project_report_draft' WHERE status='pending'`)
	tx, err := p.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	predicate, args := w.supported(0)
	job, err := claimTxSupported(ctx, tx, "expired", time.Minute, 4, predicate, args)
	if err != nil {
		tx.Rollback(ctx)
		t.Fatal(err)
	}
	if job == nil {
		tx.Rollback(ctx)
		t.Fatal("missing expired fixture")
	}
	if err := tx.Commit(ctx); err != nil {
		t.Fatal(err)
	}
	exec(t, p, `UPDATE execution_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=$1::uuid`, job.ID)
	if n, err := w.PollOnce(ctx); n != 1 || err != nil {
		t.Fatalf("registered recovery: %d %v", n, err)
	}
	if h.recoveries != 1 {
		t.Fatalf("recovery calls=%d", h.recoveries)
	}
	count(t, p, `SELECT count(*) FROM execution_attempts WHERE finished_at IS NULL`, 0)
	enqueue(t, p, project, scheduler.DailySnapshot, scheduler.Day(time.Now()).AddDate(0, 0, 2))
	exec(t, p, `UPDATE execution_jobs SET action='project_report_draft' WHERE status='pending'`)
	h.empty = true
	if n, err := w.PollOnce(ctx); n != 1 || err == nil || errors.Is(err, ErrLease) {
		t.Fatalf("empty handler accepted: %d %v", n, err)
	}
	count(t, p, `SELECT count(*) FROM execution_jobs WHERE status='failed'`, 1)
	count(t, p, `SELECT count(*) FROM audit_logs WHERE action='registered_effect'`, 2)
}
