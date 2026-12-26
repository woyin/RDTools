package execution

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// terminalCommitHandler commits the job's terminal state under its lease and then
// keeps the handler alive long enough for several monitor ticks to observe it.
// This reproduces the window between the handler's terminal commit and stopMonitor.
type terminalCommitHandler struct {
	pool      *pgxpool.Pool
	committed chan struct{}
	release   chan struct{}
	ctxErr    chan error
}

func (h *terminalCommitHandler) Validate(Job) error { return nil }
func (h *terminalCommitHandler) RecoverTx(context.Context, pgx.Tx, Job) error {
	return nil
}
func (h *terminalCommitHandler) Execute(ctx context.Context, j Job) error {
	tx, e := h.pool.Begin(ctx)
	if e != nil {
		return e
	}
	defer tx.Rollback(context.WithoutCancel(ctx))
	if e = MarkRunningTx(ctx, tx, j.Lease); e != nil {
		return e
	}
	if e = CompleteTx(ctx, tx, j.Lease, "succeeded", "", ""); e != nil {
		return e
	}
	if e = tx.Commit(ctx); e != nil {
		return e
	}
	close(h.committed)
	<-h.release
	h.ctxErr <- ctx.Err()
	return nil
}

// TestPostgresWorkerMonitorTerminalCommitIsNotLeaseLoss pins X1: once the handler
// has committed the terminal outcome for its own lease, the monitor must stop
// quietly instead of reporting ErrLease or cancelling the task context.
func TestPostgresWorkerMonitorTerminalCommitIsNotLeaseLoss(t *testing.T) {
	p := database(t)
	ctx := context.Background()
	w := worker(p)
	w.Options.LeaseDuration = 240 * time.Millisecond
	w.Options.TaskTimeout = 5 * time.Second
	h := &terminalCommitHandler{pool: p, committed: make(chan struct{}), release: make(chan struct{}), ctxErr: make(chan error, 1)}
	w.Options.Handlers = map[HandlerKey]JobHandler{{Action: "agent_run"}: h}
	exec(t, p, `INSERT INTO execution_jobs(id,project_id,action,lineage_status,payload,status,cancel_requested,attempt_count,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,'agent_run','legacy_unresolved','{}','pending',false,0,now(),now())`, project)
	done := make(chan error, 1)
	go func() { _, e := w.PollOnce(ctx); done <- e }()
	select {
	case <-h.committed:
	case <-time.After(5 * time.Second):
		t.Fatal("handler did not commit terminal state")
	}
	// Let watch (60ms) and heartbeat (80ms) ticks run against the committed row.
	time.Sleep(400 * time.Millisecond)
	close(h.release)
	select {
	case e := <-done:
		if e != nil {
			t.Fatalf("terminal completion reported as failure: %v", e)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("poll stalled")
	}
	if e := <-h.ctxErr; e != nil {
		t.Fatalf("monitor cancelled the task context after terminal commit: %v", e)
	}
	count(t, p, "SELECT count(*) FROM execution_jobs WHERE status='succeeded' AND error_code IS NULL", 1)
	count(t, p, "SELECT count(*) FROM execution_attempts WHERE status='succeeded' AND finished_at IS NOT NULL", 1)
}

// leaseLossHandler starts under a live lease, waits for the monitor to cancel it,
// then attempts a fenced terminal write using a non-cancelled context.
type leaseLossHandler struct {
	pool     *pgxpool.Pool
	started  chan struct{}
	writeErr chan error
}

func (h *leaseLossHandler) Validate(Job) error { return nil }
func (h *leaseLossHandler) RecoverTx(context.Context, pgx.Tx, Job) error {
	return nil
}
func (h *leaseLossHandler) Execute(ctx context.Context, j Job) error {
	tx, e := h.pool.Begin(ctx)
	if e != nil {
		return e
	}
	if e = MarkRunningTx(ctx, tx, j.Lease); e != nil {
		tx.Rollback(ctx)
		return e
	}
	if e = tx.Commit(ctx); e != nil {
		return e
	}
	close(h.started)
	<-ctx.Done()
	wctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 2*time.Second)
	defer cancel()
	write, e := h.pool.Begin(wctx)
	if e != nil {
		h.writeErr <- e
		return e
	}
	defer write.Rollback(wctx)
	e = CompleteTx(wctx, write, j.Lease, "succeeded", "", "")
	h.writeErr <- e
	return ctx.Err()
}

// TestPostgresWorkerMonitorGenuineLeaseLossBlocksWrite proves that real lease
// loss (expired lease or a reassigned owner/token) still cancels the task and
// rejects any terminal write under the stale lease.
func TestPostgresWorkerMonitorGenuineLeaseLossBlocksWrite(t *testing.T) {
	for _, tc := range []struct {
		name       string
		breakLease string
	}{
		{"expired", `UPDATE execution_jobs SET lease_expires_at=clock_timestamp()-interval '1 second'`},
		{"reassigned", `UPDATE execution_jobs SET lease_owner='other-worker',lease_token=gen_random_uuid()`},
	} {
		t.Run(tc.name, func(t *testing.T) {
			p := database(t)
			ctx := context.Background()
			w := worker(p)
			w.Options.LeaseDuration = 240 * time.Millisecond
			w.Options.TaskTimeout = 5 * time.Second
			h := &leaseLossHandler{pool: p, started: make(chan struct{}), writeErr: make(chan error, 1)}
			w.Options.Handlers = map[HandlerKey]JobHandler{{Action: "agent_run"}: h}
			exec(t, p, `INSERT INTO execution_jobs(id,project_id,action,lineage_status,payload,status,cancel_requested,attempt_count,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,'agent_run','legacy_unresolved','{}','pending',false,0,now(),now())`, project)
			done := make(chan error, 1)
			go func() { _, e := w.PollOnce(ctx); done <- e }()
			select {
			case <-h.started:
			case <-time.After(5 * time.Second):
				t.Fatal("handler did not start")
			}
			exec(t, p, tc.breakLease)
			select {
			case e := <-done:
				if !errors.Is(e, ErrLease) {
					t.Fatalf("genuine lease loss must surface ErrLease, got %v", e)
				}
			case <-time.After(5 * time.Second):
				t.Fatal("lease loss not detected")
			}
			select {
			case e := <-h.writeErr:
				if !errors.Is(e, ErrLease) {
					t.Fatalf("stale lease write must be rejected with ErrLease, got %v", e)
				}
			case <-time.After(5 * time.Second):
				t.Fatal("write attempt did not report")
			}
			count(t, p, "SELECT count(*) FROM execution_jobs WHERE status='running' AND error_code IS NULL", 1)
			count(t, p, "SELECT count(*) FROM execution_attempts WHERE status='running' AND finished_at IS NULL", 1)
			count(t, p, "SELECT count(*) FROM audit_logs WHERE action IN('execution_succeeded','execution_failed','execution_cancelled')", 0)
		})
	}
}
