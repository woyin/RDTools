package execution

import (
	"context"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/scheduler"
	"testing"
	"time"
)

func TestPostgresHeartbeatAndCancel(t *testing.T) {
	p := database(t)
	ctx := context.Background()
	w := worker(p)
	w.Options.LeaseDuration = 240 * time.Millisecond
	w.Options.TaskTimeout = 3 * time.Second
	enqueue(t, p, project, scheduler.AIHealth, scheduler.Day(time.Now()))
	started := make(chan struct{})
	w.Options.Maintenance.Generate = func(ctx context.Context, m []ai.Message, n int) (ai.Completion, error) {
		close(started)
		<-ctx.Done()
		return ai.Completion{}, ctx.Err()
	}
	done := make(chan error, 1)
	go func() { _, e := w.PollOnce(ctx); done <- e }()
	select {
	case <-started:
	case <-time.After(5 * time.Second):
		t.Fatal("not started")
	}
	timer := time.NewTimer(600 * time.Millisecond)
	<-timer.C
	count(t, p, "SELECT count(*) FROM execution_jobs WHERE lease_expires_at>clock_timestamp() AND status='running'", 1)
	var id string
	if e := p.QueryRow(ctx, "SELECT id::text FROM execution_jobs").Scan(&id); e != nil {
		t.Fatal(e)
	}
	tx, e := trackedBegin(t, p, ctx)
	if e != nil {
		t.Fatal(e)
	}
	if outcome, e := CancelTx(ctx, tx, project, id); e != nil || outcome != "cancel_requested" {
		t.Fatal(outcome, e)
	}
	if e = tx.Commit(ctx); e != nil {
		t.Fatal(e)
	}
	select {
	case e := <-done:
		if e != nil {
			t.Fatal(e)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("cancellation stalled")
	}
	count(t, p, "SELECT count(*) FROM execution_jobs WHERE status='cancelled'", 1)
	count(t, p, "SELECT count(*) FROM execution_attempts WHERE status='cancelled' AND finished_at IS NOT NULL", 1)
	count(t, p, "SELECT count(*) FROM notifications", 0)
}
func TestPostgresWorkerShutdownAndTimeout(t *testing.T) {
	p := database(t)
	w := worker(p)
	w.Options.DrainTimeout = 50 * time.Millisecond
	w.Options.TaskTimeout = time.Second
	enqueue(t, p, project, scheduler.AIHealth, scheduler.Day(time.Now()))
	started := make(chan struct{})
	w.Options.Maintenance.Generate = func(ctx context.Context, m []ai.Message, n int) (ai.Completion, error) {
		close(started)
		<-ctx.Done()
		return ai.Completion{}, ctx.Err()
	}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() { done <- w.Run(ctx) }()
	select {
	case <-started:
	case <-time.After(5 * time.Second):
		t.Fatal("not started")
	}
	cancel()
	select {
	case e := <-done:
		if e != nil {
			t.Fatal(e)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("shutdown stalled")
	}
	count(t, p, "SELECT count(*) FROM execution_jobs WHERE status='running'", 1)
	count(t, p, "SELECT count(*) FROM execution_attempts WHERE finished_at IS NULL", 1)
	exec(t, p, "UPDATE execution_jobs SET lease_expires_at=clock_timestamp()-interval '1 second'")
	w.Options.Backoff = 0
	w.Options.TaskTimeout = 50 * time.Millisecond
	w.Options.Maintenance.Generate = func(ctx context.Context, m []ai.Message, n int) (ai.Completion, error) {
		<-ctx.Done()
		return ai.Completion{}, ctx.Err()
	}
	if _, e := w.PollOnce(context.Background()); e == nil {
		t.Fatal("timeout not reported")
	}
	count(t, p, "SELECT count(*) FROM execution_jobs WHERE status='pending'", 1)
	count(t, p, "SELECT count(*) FROM execution_attempts WHERE finished_at IS NOT NULL", 2)
	count(t, p, "SELECT count(*) FROM notifications", 0)
}
