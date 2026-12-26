package execution

import (
	"context"
	"errors"
	"fmt"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/woyin/RDTools/backend-go/internal/scheduler"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"path/filepath"
	"time"
)

// Options controls the worker identity, timing, concurrency, and supported handlers.
type Options struct {
	WorkerID                                                        string
	LeaseDuration, TaskTimeout, PollInterval, DrainTimeout, Backoff time.Duration
	MaxConcurrent                                                   int
	Maintenance                                                     store.MaintenanceOptions
	OnError                                                         func(error)
	Handlers                                                        map[HandlerKey]JobHandler
	AIProvider, AIModel                                             string
}

// DefaultOptions returns the default timing and concurrency settings for the supplied worker ID.
func DefaultOptions(worker string) Options {
	return Options{WorkerID: worker, LeaseDuration: 120 * time.Second, TaskTimeout: 90 * time.Second, PollInterval: time.Second, DrainTimeout: 30 * time.Second, Backoff: DefaultBackoff, MaxConcurrent: 4}
}

// validate checks the worker’s timing and concurrency constraints.
func (o Options) validate() error {
	if o.WorkerID == "" || o.LeaseDuration < time.Millisecond || o.TaskTimeout <= 0 || o.PollInterval <= 0 || o.DrainTimeout <= 0 || o.Backoff < 0 || o.MaxConcurrent <= 0 {
		return errors.New("invalid worker options")
	}
	for key, handler := range o.Handlers {
		if handler == nil || key.Action == "" || (key.Action == "scheduled_task" && (key.Kind == "" || key.Kind == scheduler.DailySnapshot || key.Kind == scheduler.AIHealth || key.Kind == scheduler.WorkspaceSweep || key.Kind == scheduler.AIAutomation || key.Kind == scheduler.AnomalyScan)) || (key.Action != "scheduled_task" && key.Kind != "") {
			return errors.New("invalid or reserved job handler")
		}
	}
	return nil
}

// Worker claims and executes supported durable jobs using fenced attempts.
type Worker struct {
	Pool    *pgxpool.Pool
	Store   *store.Store
	Options Options
}

func (w *Worker) validate() error {
	if w.Pool == nil || w.Store == nil {
		return errors.New("worker requires pool and store")
	}
	return w.Options.validate()
}

// Run stops claims immediately on cancellation and allows the current job a
// bounded drain. An unfinished lease remains recoverable; it is never success.
func (w *Worker) Run(ctx context.Context) error {
	if e := w.validate(); e != nil {
		return e
	}
	for ctx.Err() == nil {
		work, cancel := context.WithCancel(context.Background())
		done := make(chan struct{})
		go func() {
			select {
			case <-done:
				return
			case <-ctx.Done():
			}
			timer := time.NewTimer(w.Options.DrainTimeout)
			defer timer.Stop()
			select {
			case <-done:
			case <-timer.C:
				cancel()
			}
		}()
		n, e := w.pollOnce(ctx, work)
		close(done)
		cancel()
		if ctx.Err() != nil {
			return nil
		}
		if e != nil {
			if w.Options.OnError == nil {
				return e
			}
			w.Options.OnError(e)
		}
		if n == 0 || e != nil {
			timer := time.NewTimer(w.Options.PollInterval)
			select {
			case <-ctx.Done():
				timer.Stop()
				return nil
			case <-timer.C:
			}
		}
	}
	return nil
}

// PollOnce claims and processes work for one poll using the supplied context.
func (w *Worker) PollOnce(ctx context.Context) (int, error) { return w.pollOnce(ctx, ctx) }
func (w *Worker) pollOnce(ctx, taskCtx context.Context) (int, error) {
	if e := w.validate(); e != nil {
		return 0, e
	}
	if e := ctx.Err(); e != nil {
		return 0, e
	}
	tx, e := w.Pool.Begin(ctx)
	if e != nil {
		return 0, e
	}
	if _, e = RecoverTx(ctx, tx, 32, w.Options.Backoff); e != nil {
		tx.Rollback(ctx)
		return 0, e
	}
	if e = w.recoverHandlers(ctx, tx); e != nil {
		tx.Rollback(ctx)
		return 0, e
	}
	if e = tx.Commit(ctx); e != nil {
		return 0, e
	}
	tx, e = w.Pool.Begin(ctx)
	if e != nil {
		return 0, e
	}
	defer tx.Rollback(ctx)
	predicate, args := w.supported(0)
	job, e := claimTxSupported(ctx, tx, w.Options.WorkerID, w.Options.LeaseDuration, w.Options.MaxConcurrent, predicate, args)
	if e == nil {
		e = tx.Commit(ctx)
	}
	if e != nil || job == nil {
		return 0, e
	}
	return 1, w.Execute(taskCtx, *job)
}

// Execute processes a claimed job using the configured handler and lease lifecycle.
func (w *Worker) Execute(ctx context.Context, job Job) error {
	if e := w.validate(); e != nil {
		return e
	}
	task, cancel := context.WithTimeout(ctx, w.Options.TaskTimeout)
	defer cancel()
	monitorCtx, stopMonitor := context.WithCancel(task)
	monitorDone := make(chan error, 1)
	go func() { monitorDone <- w.monitor(monitorCtx, job.Lease, cancel) }()
	e := w.executeTx(task, job)
	stopMonitor()
	monitorErr := <-monitorDone
	if e == nil {
		return nil
	}
	if monitorErr != nil && !errors.Is(monitorErr, context.Canceled) {
		e = monitorErr
	}
	if ctx.Err() != nil {
		return ctx.Err()
	}
	if errors.Is(e, ErrLease) {
		return e
	}
	finishCtx, finishCancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer finishCancel()
	tx, err := w.Pool.Begin(finishCtx)
	if err != nil {
		return err
	}
	defer tx.Rollback(finishCtx)
	outcome, code := "failed", "scheduled_task_failed"
	if errors.Is(e, ErrCancelled) {
		outcome, code = "cancelled", "cancelled"
	} else if errors.Is(e, context.DeadlineExceeded) {
		code = "provider_timeout"
	} else {
		var failure *Failure
		if errors.As(e, &failure) {
			code = failure.Code
		}
	}
	if err = CompleteTx(finishCtx, tx, job.Lease, outcome, code, "execution task failed; inspect provider/worker diagnostics"); err != nil {
		return err
	}
	runStatus := outcome
	if outcome == "failed" {
		var retried bool
		if retried, err = RetryTx(finishCtx, tx, job.ID, w.Options.Backoff); err != nil {
			return err
		}
		if retried {
			runStatus = "pending"
		}
	}
	if err = syncAIAutomationRun(finishCtx, tx, job.Lease.JobID, runStatus, code); err != nil {
		return err
	}
	if err = tx.Commit(finishCtx); err != nil {
		return err
	}
	if outcome == "cancelled" {
		return nil
	}
	return fmt.Errorf("job %s: %s", job.ID, code)
}

// terminalStatus reports whether a job has committed a terminal state.
func terminalStatus(status string) bool {
	return status == "succeeded" || status == "failed" || status == "cancelled"
}

// ownedStatus reads the job status for the exact lease owner and token.
// A missing row means the lease was reclaimed or reassigned and is a real loss.
func (w *Worker) ownedStatus(ctx context.Context, l Lease) (string, error) {
	var status string
	e := w.Pool.QueryRow(ctx, `SELECT status FROM execution_jobs WHERE id=$1::uuid AND lease_token=$2::uuid AND lease_owner=$3`, l.JobID, l.Token, l.Owner).Scan(&status)
	if e == pgx.ErrNoRows {
		return "", ErrLease
	}
	return status, e
}

func (w *Worker) monitor(ctx context.Context, l Lease, cancel context.CancelFunc) error {
	heartbeat := time.NewTicker(w.Options.LeaseDuration / 3)
	defer heartbeat.Stop()
	watch := time.NewTicker(min(250*time.Millisecond, w.Options.LeaseDuration/4))
	defer watch.Stop()
	for {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-heartbeat.C:
			ok, e := Heartbeat(ctx, w.Pool, l, w.Options.LeaseDuration)
			if e != nil {
				cancel()
				return e
			}
			if !ok {
				// A handler may commit the terminal outcome for this lease before
				// stopMonitor runs. That is normal completion, not lease loss.
				status, se := w.ownedStatus(ctx, l)
				if se == nil && terminalStatus(status) {
					return nil
				}
				cancel()
				return ErrLease
			}
		case <-watch.C:
			var cancelled, live bool
			var status string
			e := w.Pool.QueryRow(ctx, `SELECT cancel_requested,status,status IN('leased','running') AND lease_expires_at>clock_timestamp() FROM execution_jobs WHERE id=$1::uuid AND lease_token=$2::uuid AND lease_owner=$3`, l.JobID, l.Token, l.Owner).Scan(&cancelled, &status, &live)
			if e == pgx.ErrNoRows {
				cancel()
				return ErrLease
			}
			if e != nil {
				cancel()
				return e
			}
			if terminalStatus(status) {
				// The handler already committed the outcome under this lease;
				// stop watching without cancelling the task context.
				return nil
			}
			if !live {
				cancel()
				return ErrLease
			}
			if cancelled {
				cancel()
				return ErrCancelled
			}
		}
	}
}

// executeTx loads the fenced job and dispatches its action through the configured or built-in execution path.
func (w *Worker) executeTx(ctx context.Context, j Job) error {
	predicate, args := w.supported(3)
	values := append([]any{j.Lease.JobID, j.Lease.Token, j.Lease.Owner}, args...)
	e := w.Pool.QueryRow(ctx, `SELECT coalesce(j.project_id::text,''),coalesce(j.idempotency_key,''),j.payload,j.action FROM execution_jobs j WHERE j.id=$1::uuid AND j.lease_token=$2::uuid AND j.lease_owner=$3 AND `+predicate, values...).Scan(&j.ProjectID, &j.Key, &j.Payload, &j.Action)
	if e != nil {
		return e
	}
	j.ID = j.Lease.JobID
	if handler := w.handler(j); handler != nil {
		return w.executeHandler(ctx, j, handler)
	}
	p, e := scheduler.Validate(j.ProjectID, j.Key, j.Payload)
	if e != nil {
		return e
	}
	tx, e := w.Pool.Begin(ctx)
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
	tx, e = w.Pool.Begin(ctx)
	if e != nil {
		return e
	}
	defer tx.Rollback(context.Background())
	if e = EnsureLease(ctx, tx, j.Lease, false); e != nil {
		return e
	}
	outcome, code, detail := "succeeded", "", ""
	switch p.Kind {
	case scheduler.AIAutomation:
		var result store.AIAutomationOutcome
		result, e = w.Store.ExecuteAIAutomationTx(ctx, tx, j.ID, j.ProjectID, j.Key, j.Payload, w.Options.Maintenance.Generate, w.Options.AIProvider, w.Options.AIModel)
		if result.Status == "failed" {
			outcome, code, detail = "failed", result.Code, "AI automation draft run failed"
		} else if result.Status == "cancelled" {
			outcome = "cancelled"
		}
	case scheduler.DailySnapshot:
		_, e = w.Store.TakeDailySnapshotsTx(ctx, tx, j.ProjectID, p.ScheduledFor)
	case scheduler.AIHealth:
		_, e = w.Store.RunDailyHealthTx(ctx, tx, j.ProjectID, w.Options.Maintenance.Generate)
	case scheduler.WorkspaceSweep:
		o := w.Options.Maintenance
		o.DeletionJobID = j.ID
		_, e = w.Store.SweepWorkspacesTx(ctx, tx, j.ProjectID, o)
	case scheduler.AnomalyScan:
		_, e = w.Store.ScanProjectAnomaliesTx(ctx, tx, j.ProjectID)
	default:
		return ErrUnsupported
	}
	if e != nil {
		return e
	}
	if p.Kind == scheduler.WorkspaceSweep {
		if e = EnsureLease(ctx, tx, j.Lease, true); e != nil {
			return e
		}
		if e = tx.Commit(ctx); e != nil {
			return e
		}
		if _, e = w.Store.DrainWorkspaceDeletionsForLease(ctx, w.Pool, store.ScheduledLease{JobID: j.Lease.JobID, Token: j.Lease.Token, Owner: j.Lease.Owner}, j.ProjectID, w.Options.Maintenance.WorkspaceRoot, 1000); e != nil {
			return e
		}
		tx, e = w.Pool.Begin(ctx)
		if e != nil {
			return e
		}
		defer tx.Rollback(context.Background())
		var pending int
		if e = tx.QueryRow(ctx, `SELECT count(*) FROM audit_logs WHERE action='workspace_delete_pending' AND changes::jsonb->>'project_id'=$1 AND changes::jsonb->>'root'=$2`, j.ProjectID, filepath.Clean(w.Options.Maintenance.WorkspaceRoot)).Scan(&pending); e != nil {
			return e
		}
		if pending > 0 {
			return &Failure{Code: "sandbox_hiccup", Cause: errors.New("workspace deletions remain pending")}
		}
	}
	if e = CompleteTx(ctx, tx, j.Lease, outcome, code, detail); e != nil {
		return e
	}
	return tx.Commit(ctx)
}
