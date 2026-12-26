package store

import (
	"context"
	"math"
	"time"
)

// QueueHealth describes the durable execution queue for readiness and admin health views.
type QueueHealth struct {
	OK                   bool    `json:"ok"`
	Pending              int     `json:"pending"`
	OldestPendingSeconds float64 `json:"oldest_pending_seconds"`
	LeasedTimeoutCount   int     `json:"leased_timeout_count"`
	FailureRate1h        float64 `json:"failure_rate_1h"`
}

// queueFailureRateCeiling is the 1h failure rate above which the queue is degraded.
const queueFailureRateCeiling = 0.5

// QueueHealth reports pending depth, the age of the oldest pending job, expired
// leases and the 1h terminal failure rate. A queue is healthy when no lease has
// expired and at most half of the last hour's terminal jobs failed.
func (s *Store) QueueHealth(ctx context.Context) (QueueHealth, error) {
	out := QueueHealth{}
	var age float64
	if err := s.pool.QueryRow(ctx, `SELECT count(*), COALESCE(EXTRACT(EPOCH FROM (now()-min(available_at))),0)::float8 FROM execution_jobs WHERE status='pending'`).Scan(&out.Pending, &age); err != nil {
		return out, err
	}
	if age < 0 {
		age = 0
	}
	out.OldestPendingSeconds = math.Round(age*100) / 100
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM execution_jobs WHERE status IN('leased','running') AND lease_expires_at IS NOT NULL AND lease_expires_at < clock_timestamp()`).Scan(&out.LeasedTimeoutCount); err != nil {
		return out, err
	}
	var failed, terminal int
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FILTER(WHERE status='failed'), count(*) FROM execution_jobs WHERE status IN('succeeded','failed','cancelled') AND updated_at >= now()-interval '1 hour'`).Scan(&failed, &terminal); err != nil {
		return out, err
	}
	if terminal > 0 {
		out.FailureRate1h = math.Round(float64(failed)/float64(terminal)*1000) / 1000
	}
	out.OK = out.LeasedTimeoutCount == 0 && out.FailureRate1h <= queueFailureRateCeiling
	return out, nil
}

// ExecutionRuntimeMetrics are the live gauge values exported on /metrics.
type ExecutionRuntimeMetrics struct {
	Pending              int
	OldestPendingSeconds float64
	Failures             int
	DatabaseSeconds      float64
	DatabaseOK           bool
}

// RuntimeMetrics samples queue depth, cumulative failures and database latency
// for the Prometheus endpoint.
func (s *Store) RuntimeMetrics(ctx context.Context) (ExecutionRuntimeMetrics, error) {
	out := ExecutionRuntimeMetrics{}
	var age float64
	if err := s.pool.QueryRow(ctx, `SELECT count(*), COALESCE(EXTRACT(EPOCH FROM (now()-min(available_at))),0)::float8 FROM execution_jobs WHERE status='pending'`).Scan(&out.Pending, &age); err != nil {
		return out, err
	}
	if age < 0 {
		age = 0
	}
	out.OldestPendingSeconds = math.Round(age*100) / 100
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM execution_jobs WHERE status='failed'`).Scan(&out.Failures); err != nil {
		return out, err
	}
	out.DatabaseOK, out.DatabaseSeconds = s.DatabaseProbe(ctx)
	return out, nil
}

// SchedulerHealth reports the most recent scheduler tick observed in execution_jobs.
type SchedulerHealth struct {
	LastTickAt any    `json:"last_tick_at"`
	LastKind   string `json:"last_kind"`
}

// FailedExecutionJob is one terminal failure surfaced by the admin health view.
type FailedExecutionJob struct {
	ID         string `json:"id"`
	Action     string `json:"action"`
	ErrorCode  string `json:"error_code"`
	FinishedAt any    `json:"finished_at"`
}

// SystemHealthReport is the admin system-health payload backed by PostgreSQL.
type SystemHealthReport struct {
	Components       map[string]any       `json:"components"`
	Queue            QueueHealth          `json:"queue"`
	Scheduler        SchedulerHealth      `json:"scheduler"`
	RecentFailedJobs []FailedExecutionJob `json:"recent_failed_jobs"`
}

// DatabaseProbe measures one database round trip.
func (s *Store) DatabaseProbe(ctx context.Context) (bool, float64) {
	started := time.Now()
	ok := s.pool.Ping(ctx) == nil
	return ok, math.Round(float64(time.Since(started).Microseconds())/10) / 100
}

// SystemHealth collects database, queue, scheduler and recent failure health.
// The caller adds the Redis component because the store does not own its URL.
func (s *Store) SystemHealth(ctx context.Context) (SystemHealthReport, error) {
	report := SystemHealthReport{Components: map[string]any{}, RecentFailedJobs: []FailedExecutionJob{}}
	ok, latency := s.DatabaseProbe(ctx)
	report.Components["database"] = map[string]any{"ok": ok, "latency_ms": latency}
	queue, err := s.QueueHealth(ctx)
	if err != nil {
		return report, err
	}
	report.Queue = queue
	report.Components["queue"] = queue
	var tick time.Time
	var kind string
	err = s.pool.QueryRow(ctx, `SELECT created_at, COALESCE(payload->>'kind','') FROM execution_jobs WHERE action='scheduled_task' AND lineage_status='system' ORDER BY created_at DESC, id DESC LIMIT 1`).Scan(&tick, &kind)
	if err == nil {
		report.Scheduler.LastTickAt = tick.UTC().Format(time.RFC3339)
		report.Scheduler.LastKind = kind
	}
	rows, err := s.pool.Query(ctx, `SELECT id::text, action, COALESCE(error_code,''), updated_at FROM execution_jobs WHERE status='failed' ORDER BY updated_at DESC, id DESC LIMIT 20`)
	if err != nil {
		return report, err
	}
	defer rows.Close()
	for rows.Next() {
		var job FailedExecutionJob
		var finished time.Time
		if err := rows.Scan(&job.ID, &job.Action, &job.ErrorCode, &finished); err != nil {
			return report, err
		}
		job.FinishedAt = finished.UTC().Format(time.RFC3339)
		report.RecentFailedJobs = append(report.RecentFailedJobs, job)
	}
	return report, rows.Err()
}
