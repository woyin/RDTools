// Package scheduler persists project maintenance intents; it never executes them.
package scheduler

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/jackc/pgx/v5"
	"time"
)

const LockID int64 = 6248119287300928
const DefaultCatchUpDays = 3
const PollInterval = time.Minute
const (
	DailySnapshot  = "daily_snapshot"
	AIHealth       = "ai_health"
	WorkspaceSweep = "workspace_sweep"
	AIAutomation   = "ai_automation"
)

// Payload is the persisted input for a scheduled execution intent.
type Payload struct {
	Kind         string    `json:"kind"`
	ProjectID    string    `json:"project_id"`
	ScheduledFor time.Time `json:"scheduled_for"`
	CatchUp      bool      `json:"catch_up,omitempty"`
	DedupeKey    string    `json:"dedupe_key,omitempty"`
}

// Day returns midnight UTC for the date containing t.
func Day(t time.Time) time.Time {
	t = t.UTC()
	return time.Date(t.Year(), t.Month(), t.Day(), 0, 0, 0, 0, time.UTC)
}

// SweepWindow returns the start of the UTC 15-minute sweep interval containing t.
func SweepWindow(t time.Time) time.Time { return t.UTC().Truncate(15 * time.Minute) }

// AutomationKey derives the idempotency key from the automation deduplication value.
func AutomationKey(dedupe string) string {
	h := sha256.Sum256([]byte(dedupe))
	return "ai-automation:" + hex.EncodeToString(h[:])
}

// Key derives the idempotency key for the project, job kind, and scheduling window.
func Key(project, kind string, window time.Time) (string, error) {
	switch kind {
	case DailySnapshot, AIHealth, AnomalyScan:
		return project + ":" + kind + ":" + Day(window).Format("2006-01-02"), nil
	case WorkspaceSweep:
		return project + ":" + kind + ":" + SweepWindow(window).Format("20060102T1504Z"), nil
	default:
		return "", fmt.Errorf("unsupported scheduled task: %s", kind)
	}
}

// Validate checks that the decoded payload agrees with the project and idempotency key.
func Validate(project, key string, raw []byte) (Payload, error) {
	var p Payload
	if err := json.Unmarshal(raw, &p); err != nil {
		return p, err
	}
	if p.ProjectID != project || p.ScheduledFor.IsZero() {
		return p, errors.New("invalid scheduled project or window")
	}
	p.ScheduledFor = p.ScheduledFor.UTC()
	if p.Kind == AIAutomation {
		if p.DedupeKey == "" || key != AutomationKey(p.DedupeKey) {
			return p, errors.New("automation source key mismatch")
		}
		return p, nil
	}
	expected, e := Key(project, p.Kind, p.ScheduledFor)
	if e != nil {
		return p, e
	}
	aligned := Day(p.ScheduledFor)
	if p.Kind == WorkspaceSweep {
		aligned = SweepWindow(p.ScheduledFor)
	}
	if p.Kind == AnomalyScan {
		aligned = AnomalyWindow(p.ScheduledFor)
	}
	if !p.ScheduledFor.Equal(aligned) || expected != key {
		return p, errors.New("scheduled task window or key mismatch")
	}
	return p, nil
}

// Enqueue writes only the intent, without committing the caller's transaction.
func Enqueue(ctx context.Context, tx pgx.Tx, project, kind string, window time.Time, catchUp bool) (bool, error) {
	key, e := Key(project, kind, window)
	if e != nil {
		return false, e
	}
	p := Payload{Kind: kind, ProjectID: project, ScheduledFor: window.UTC(), CatchUp: catchUp}
	raw, e := json.Marshal(p)
	if e != nil {
		return false, e
	}
	if _, e = Validate(project, key, raw); e != nil {
		return false, e
	}
	return insertIntent(ctx, tx, project, key, raw)
}
func insertIntent(ctx context.Context, tx pgx.Tx, project, key string, raw []byte) (bool, error) {
	tag, e := tx.Exec(ctx, `INSERT INTO execution_jobs(id,project_id,action,idempotency_key,payload,lineage_status,status,cancel_requested,attempt_count,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,'scheduled_task',$2,$3::json,'system','pending',false,0,now(),now()) ON CONFLICT(action,idempotency_key) DO NOTHING`, project, key, string(raw))
	return tag.RowsAffected() == 1, e
}

// TickTx elects one scheduler for this transaction. The caller commits or rolls
// back; the advisory lock remains held until then. Zero means loser or deduped.
func TickTx(ctx context.Context, tx pgx.Tx, now time.Time, catchUpDays int) (int, error) {
	if catchUpDays < 0 {
		return 0, errors.New("catch-up days must be nonnegative")
	}
	var locked bool
	if e := tx.QueryRow(ctx, "SELECT pg_try_advisory_xact_lock($1)", LockID).Scan(&locked); e != nil {
		return 0, e
	}
	if !locked {
		return 0, nil
	}
	rows, e := tx.Query(ctx, "SELECT id::text FROM projects WHERE status='active' ORDER BY id")
	if e != nil {
		return 0, e
	}
	projects := []string{}
	for rows.Next() {
		var p string
		if e = rows.Scan(&p); e != nil {
			rows.Close()
			return 0, e
		}
		projects = append(projects, p)
	}
	e = rows.Err()
	rows.Close()
	if e != nil {
		return 0, e
	}
	count := 0
	for _, p := range projects {
		for offset := catchUpDays; offset >= 0; offset-- {
			for _, kind := range []string{DailySnapshot, AIHealth} {
				created, e := Enqueue(ctx, tx, p, kind, Day(now).AddDate(0, 0, -offset), offset > 0)
				if e != nil {
					return 0, e
				}
				if created {
					count++
				}
			}
		}
		created, e := Enqueue(ctx, tx, p, WorkspaceSweep, SweepWindow(now), false)
		if e != nil {
			return 0, e
		}
		if created {
			count++
		}
		created, e = Enqueue(ctx, tx, p, AnomalyScan, AnomalyWindow(now), false)
		if e != nil {
			return 0, e
		}
		if created {
			count++
		}
		if now.UTC().Weekday() == time.Monday && now.UTC().Hour() >= 9 {
			n, e := weekly(ctx, tx, p, now.UTC())
			if e != nil {
				return 0, e
			}
			count += n
		}
	}
	return count, nil
}

// Beginner opens a transaction for a scheduler tick.
type Beginner interface {
	Begin(context.Context) (pgx.Tx, error)
}

// Tick evaluates due intents and commits the resulting jobs in a single transaction.
func Tick(ctx context.Context, db Beginner, now time.Time, catchUpDays int) (int, error) {
	tx, e := db.Begin(ctx)
	if e != nil {
		return 0, e
	}
	defer tx.Rollback(ctx)
	n, e := TickTx(ctx, tx, now, catchUpDays)
	if e != nil {
		return 0, e
	}
	return n, tx.Commit(ctx)
}

// Loop reports failures and retries within five seconds, matching the Python
// scheduler. Cancellation stops polling; committed intents remain durable.
func Loop(ctx context.Context, db Beginner, poll time.Duration, catchUpDays int, onError func(error)) error {
	if poll <= 0 || catchUpDays < 0 {
		return errors.New("invalid scheduler poll/catch-up limits")
	}
	for {
		_, e := Tick(ctx, db, time.Now(), catchUpDays)
		if ctx.Err() != nil {
			return ctx.Err()
		}
		delay := poll
		if e != nil {
			if onError == nil {
				return e
			}
			onError(e)
			delay = min(poll, 5*time.Second)
		}
		timer := time.NewTimer(delay)
		select {
		case <-ctx.Done():
			timer.Stop()
			return ctx.Err()
		case <-timer.C:
		}
	}
}
