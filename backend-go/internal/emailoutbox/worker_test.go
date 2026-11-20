package emailoutbox

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"os"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

func TestBackoff(t *testing.T) {
	for _, tc := range []struct {
		attempt int
		seconds int
	}{{-1, 30}, {0, 30}, {1, 30}, {2, 120}, {3, 600}, {4, 1800}, {5, 3600}, {9, 3600}} {
		if got := backoff(tc.attempt); got != time.Duration(tc.seconds)*time.Second {
			t.Fatalf("attempt %d=%s", tc.attempt, got)
		}
	}
}
func TestUnconfiguredIdleAndStop(t *testing.T) {
	stats, err := Process(context.Background(), nil, DefaultConfig(), time.Time{}, 50)
	if err != nil || stats != (Stats{}) {
		t.Fatalf("unconfigured=%+v %v", stats, err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	finished := make(chan error, 1)
	go func() { finished <- Run(ctx, nil, DefaultConfig(), time.Hour) }()
	cancel()
	select {
	case err := <-finished:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(time.Second):
		t.Fatal("idle worker did not stop")
	}
	if err := Run(context.Background(), nil, Config{}, 0); err == nil {
		t.Fatal("invalid poll accepted")
	}
	cfg := DefaultConfig()
	cfg.SMTPHost = "example.test"
	cfg.SMTPFrom = "test@example.test"
	cfg.SMTPPort = 0
	if _, err := Process(context.Background(), nil, cfg, time.Time{}, 1); err == nil {
		t.Fatal("invalid SMTP config accepted")
	}
	cfg.SMTPPort = 587
	if _, err := Process(context.Background(), nil, cfg, time.Time{}, -1); err == nil {
		t.Fatal("negative limit accepted")
	}
}

type outboxDB struct{ pool *pgxpool.Pool }

func newOutboxDB(t *testing.T) *outboxDB {
	t.Helper()
	url := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if url == "" {
		t.Skip("set RDTOOLS_TEST_DATABASE_URL to run isolated-schema email outbox PostgreSQL tests")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	admin, err := pgxpool.New(ctx, url)
	if err != nil {
		t.Fatal(err)
	}
	suffix := make([]byte, 12)
	if _, err = rand.Read(suffix); err != nil {
		admin.Close()
		t.Fatal(err)
	}
	schema := "emailoutbox_test_" + hex.EncodeToString(suffix)
	identifier := pgx.Identifier{schema}.Sanitize()
	if _, err = admin.Exec(ctx, `CREATE SCHEMA `+identifier); err != nil {
		admin.Close()
		t.Fatal(err)
	}
	t.Cleanup(func() {
		cleanup, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		if _, err := admin.Exec(cleanup, `DROP SCHEMA `+identifier+` CASCADE`); err != nil {
			t.Errorf("drop private schema %s: %v", schema, err)
		}
		admin.Close()
	})
	cfg, err := pgxpool.ParseConfig(url)
	if err != nil {
		t.Fatal(err)
	}
	cfg.ConnConfig.RuntimeParams["search_path"] = schema
	cfg.MaxConns = 5
	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	// Only the queue's real columns and constraints are needed; no public tables
	// or user rows are referenced or changed by these consumer tests.
	_, err = pool.Exec(ctx, `CREATE TABLE email_outbox (
 id uuid PRIMARY KEY,notification_id uuid,recipient varchar(320) NOT NULL,
 subject varchar(500) NOT NULL,body_html text NOT NULL DEFAULT '',body_text text NOT NULL DEFAULT '',
 status varchar(20) NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','sent','failed')),
 attempts integer NOT NULL DEFAULT 0,last_error text,next_attempt_at timestamptz,sent_at timestamptz,
 created_at timestamp NOT NULL DEFAULT now(),updated_at timestamp NOT NULL DEFAULT now());
 CREATE INDEX ON email_outbox(status,next_attempt_at)`)
	if err != nil {
		t.Fatal(err)
	}
	return &outboxDB{pool: pool}
}
func (db *outboxDB) seed(t *testing.T, recipient, subject, status string, attempts int, due *time.Time) string {
	t.Helper()
	var id string
	err := db.pool.QueryRow(context.Background(), `INSERT INTO email_outbox(id,recipient,subject,body_text,body_html,status,attempts,last_error,next_attempt_at) VALUES(gen_random_uuid(),$1,$2,'正文','<p>正文</p>',$3,$4,'old failure',$5) RETURNING id::text`, recipient, subject, status, attempts, due).Scan(&id)
	if err != nil {
		t.Fatal(err)
	}
	return id
}

type outboxState struct {
	status     string
	attempts   int
	lastError  *string
	next, sent *time.Time
}

func (db *outboxDB) state(t *testing.T, id string) outboxState {
	t.Helper()
	var s outboxState
	if err := db.pool.QueryRow(context.Background(), `SELECT status,attempts,last_error,next_attempt_at,sent_at FROM email_outbox WHERE id=$1::uuid`, id).Scan(&s.status, &s.attempts, &s.lastError, &s.next, &s.sent); err != nil {
		t.Fatal(err)
	}
	return s
}
func TestProcessPG(t *testing.T) {
	db := newOutboxDB(t)
	now := time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
	earlier := now.Add(-time.Minute)
	good := db.seed(t, "good@example.test", "first", "pending", 0, &earlier)
	poison := db.seed(t, "reject@example.test", "poison", "pending", 0, &now)
	terminal := db.seed(t, "reject@example.test", "terminal", "pending", 4, &now)
	second := db.seed(t, "second@example.test", "second", "pending", 2, &now)
	future := now.Add(time.Hour)
	futureID := db.seed(t, "future@example.test", "future", "pending", 0, &future)
	nullID := db.seed(t, "null@example.test", "null", "pending", 0, nil)
	sentID := db.seed(t, "sent@example.test", "sent", "sent", 1, &now)
	failedID := db.seed(t, "failed@example.test", "failed", "failed", 5, &now)
	type commitCheck struct {
		status string
		err    error
	}
	checks := make(chan commitCheck, 1)
	f := localSMTP(t, smtpOptions{rejectRecipient: "reject", onData: func(body string) {
		if strings.Contains(body, "Subject: second") {
			var check commitCheck
			check.err = db.pool.QueryRow(context.Background(), `SELECT status FROM email_outbox WHERE id=$1::uuid`, good).Scan(&check.status)
			checks <- check
		}
	}})
	stats, err := Process(context.Background(), db.pool, f.cfg, now, 50)
	if err != nil {
		t.Fatal(err)
	}
	if stats != (Stats{Sent: 2, Retried: 1, Failed: 1}) {
		t.Fatalf("stats=%+v", stats)
	}
	select {
	case check := <-checks:
		if check.err != nil || check.status != "sent" {
			t.Fatalf("first row was not committed before next send: %+v", check)
		}
	default:
		t.Fatal("second SMTP send did not run")
	}
	for _, id := range []string{good, second} {
		s := db.state(t, id)
		if s.status != "sent" || s.sent == nil || !s.sent.Equal(now) || s.lastError != nil || s.next != nil {
			t.Fatalf("sent state=%+v", s)
		}
	}
	if s := db.state(t, second); s.attempts != 3 {
		t.Fatalf("success attempt=%d", s.attempts)
	}
	s := db.state(t, poison)
	if s.attempts != 1 || s.status != "pending" || s.next == nil || !s.next.Equal(now.Add(30*time.Second)) || s.lastError == nil || !strings.Contains(*s.lastError, "550") {
		t.Fatalf("retry=%+v", s)
	}
	s = db.state(t, terminal)
	if s.status != "failed" || s.attempts != 5 || s.next != nil || s.lastError == nil {
		t.Fatalf("terminal=%+v", s)
	}
	for _, id := range []string{futureID, nullID} {
		if s := db.state(t, id); s.attempts != 0 {
			t.Fatalf("ineligible pending row changed: %+v", s)
		}
	}
	if db.state(t, sentID).attempts != 1 || db.state(t, failedID).attempts != 5 {
		t.Fatal("non-pending row changed")
	}
	stats, err = Process(context.Background(), db.pool, f.cfg, now, 50)
	if err != nil || stats != (Stats{}) {
		t.Fatalf("early retry: %+v %v", stats, err)
	}
	for attempt := 2; attempt <= 5; attempt++ {
		s = db.state(t, poison)
		due := *s.next
		stats, err = Process(context.Background(), db.pool, f.cfg, due, 1)
		if err != nil {
			t.Fatal(err)
		}
		s = db.state(t, poison)
		if s.attempts != attempt {
			t.Fatalf("attempt=%d want %d", s.attempts, attempt)
		}
		if attempt < 5 {
			if stats.Retried != 1 || s.next == nil || !s.next.Equal(due.Add(backoff(attempt))) {
				t.Fatalf("retry %d: %+v %+v", attempt, stats, s)
			}
		} else if stats.Failed != 1 || s.status != "failed" || s.next != nil {
			t.Fatalf("permanent failure: %+v %+v", stats, s)
		}
	}
	if f.count.Load() != 2 {
		t.Fatalf("SMTP sends=%d", f.count.Load())
	}
}
func TestProcessConcurrentPG(t *testing.T) {
	db := newOutboxDB(t)
	now := time.Now().UTC()
	firstDue := now.Add(-time.Minute)
	first := db.seed(t, "first@example.test", "blocked", "pending", 0, &firstDue)
	second := db.seed(t, "second@example.test", "available", "pending", 0, &now)
	started := make(chan struct{})
	release := make(chan struct{})
	var once sync.Once
	// Register release cleanup after SMTP cleanup so a failing assertion cannot
	// leave the test server waiting forever inside onData.
	f := localSMTP(t, smtpOptions{onData: func(body string) {
		if strings.Contains(body, "Subject: blocked") {
			close(started)
			<-release
		}
	}})
	unblock := func() { once.Do(func() { close(release) }) }
	t.Cleanup(unblock)
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	type result struct {
		stats Stats
		err   error
	}
	finished := make(chan result, 1)
	go func() { stats, err := Process(ctx, db.pool, f.cfg, now, 1); finished <- result{stats, err} }()
	select {
	case <-started:
	case <-ctx.Done():
		t.Fatal("first worker did not reach SMTP")
	}
	stats, err := Process(ctx, db.pool, f.cfg, now, 50)
	if err != nil || stats != (Stats{Sent: 1}) {
		t.Fatalf("second worker: %+v %v", stats, err)
	}
	if db.state(t, second).status != "sent" || db.state(t, first).status != "pending" {
		t.Fatal("locked row was not skipped")
	}
	unblock()
	select {
	case r := <-finished:
		if r.err != nil || r.stats != (Stats{Sent: 1}) {
			t.Fatalf("first worker: %+v %v", r.stats, r.err)
		}
	case <-ctx.Done():
		t.Fatal("first worker did not finish")
	}
	if f.count.Load() != 2 || db.state(t, first).attempts != 1 || db.state(t, second).attempts != 1 {
		t.Fatal("concurrent duplicate send")
	}
}
func TestProcessCanceledPG(t *testing.T) {
	db := newOutboxDB(t)
	now := time.Now().UTC()
	id := db.seed(t, "to@example.test", "cancel", "pending", 0, &now)
	f := localSMTP(t, smtpOptions{stallGreeting: true})
	ctx, cancel := context.WithTimeout(context.Background(), 50*time.Millisecond)
	defer cancel()
	if _, err := Process(ctx, db.pool, f.cfg, now, 1); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("cancel error=%v", err)
	}
	if s := db.state(t, id); s.attempts != 0 || s.status != "pending" {
		t.Fatalf("cancellation consumed attempt: %+v", s)
	}
	// A new worker must be able to acquire the same row after rollback.
	goodSMTP := localSMTP(t, smtpOptions{})
	stats, err := Process(context.Background(), db.pool, goodSMTP.cfg, now, 1)
	if err != nil || stats.Sent != 1 {
		t.Fatalf("lock not released: %+v %v", stats, err)
	}
}

func TestProcessCommitFailureCanDuplicatePG(t *testing.T) {
	db := newOutboxDB(t)
	now := time.Now().UTC()
	id := db.seed(t, "to@example.test", "ambiguous delivery", "pending", 0, &now)
	_, err := db.pool.Exec(context.Background(), `CREATE FUNCTION reject_outbox_update() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'simulated queue write failure'; END $$;
 CREATE TRIGGER reject_outbox_update BEFORE UPDATE ON email_outbox FOR EACH ROW EXECUTE FUNCTION reject_outbox_update()`)
	if err != nil {
		t.Fatal(err)
	}
	f := localSMTP(t, smtpOptions{})
	stats, err := Process(context.Background(), db.pool, f.cfg, now, 1)
	if err == nil || stats != (Stats{}) || f.count.Load() != 1 {
		t.Fatalf("expected accepted SMTP plus DB failure: %+v %v sends=%d", stats, err, f.count.Load())
	}
	if s := db.state(t, id); s.status != "pending" || s.attempts != 0 {
		t.Fatalf("failed transaction persisted: %+v", s)
	}
	if _, err := db.pool.Exec(context.Background(), `DROP TRIGGER reject_outbox_update ON email_outbox`); err != nil {
		t.Fatal(err)
	}
	stats, err = Process(context.Background(), db.pool, f.cfg, now, 1)
	if err != nil || stats.Sent != 1 || f.count.Load() != 2 {
		t.Fatalf("ambiguous delivery did not demonstrate duplicate window: %+v %v sends=%d", stats, err, f.count.Load())
	}
}

func TestProcessFailureTruncationPG(t *testing.T) {
	db := newOutboxDB(t)
	now := time.Now().UTC()
	id := db.seed(t, "reject@example.test", "long SMTP error", "pending", 0, &now)
	f := localSMTP(t, smtpOptions{rejectRecipient: "reject", rejectResponse: strings.Repeat("错", 2200)})
	stats, err := Process(context.Background(), db.pool, f.cfg, now, 1)
	if err != nil || stats.Retried != 1 {
		t.Fatalf("retry: %+v %v", stats, err)
	}
	state := db.state(t, id)
	if state.lastError == nil || len([]rune(*state.lastError)) != 2000 {
		t.Fatalf("error was not truncated to 2000 characters: %+v", state)
	}
}
