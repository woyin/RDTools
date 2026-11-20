package execution

import (
	"context"
	"errors"
	"fmt"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/migrate"
	"github.com/woyin/RDTools/backend-go/internal/scheduler"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"os"
	"sync"
	"testing"
	"time"
)

const project = "00000000-0000-0000-0000-000000000001"

func database(t *testing.T) *pgxpool.Pool {
	t.Helper()
	url := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if url == "" {
		t.Skip("RDTOOLS_TEST_DATABASE_URL not set; isolated execution PG tests skipped")
	}
	ctx := context.Background()
	c, e := pgx.Connect(ctx, url)
	if e != nil {
		t.Fatal(e)
	}
	schema := fmt.Sprintf("execution_test_%d", time.Now().UnixNano())
	q := pgx.Identifier{schema}.Sanitize()
	if _, e = c.Exec(ctx, "CREATE SCHEMA "+q); e != nil {
		t.Fatal(e)
	}
	t.Cleanup(func() { c.Exec(ctx, "DROP SCHEMA "+q+" CASCADE"); c.Close(ctx) })
	if _, e = migrate.Run(ctx, c, schema, "up", "head"); e != nil {
		t.Fatal(e)
	}
	cfg, e := pgxpool.ParseConfig(url)
	if e != nil {
		t.Fatal(e)
	}
	cfg.ConnConfig.RuntimeParams["search_path"] = schema
	cfg.MaxConns = 8
	p, e := pgxpool.NewWithConfig(ctx, cfg)
	if e != nil {
		t.Fatal(e)
	}
	t.Cleanup(p.Close)
	exec(t, p, `INSERT INTO users(id,username,email,is_active,role) VALUES('00000000-0000-0000-0000-000000000001','worker','worker',true,'admin');INSERT INTO projects(id,name,key,status,owner_id) SELECT id,'Work','W','active',id FROM users;`)
	return p
}
func exec(t *testing.T, p *pgxpool.Pool, sql string, args ...any) {
	t.Helper()
	if _, e := p.Exec(context.Background(), sql, args...); e != nil {
		t.Fatal(e)
	}
}
func count(t *testing.T, p *pgxpool.Pool, sql string, want int) {
	t.Helper()
	var n int
	if e := p.QueryRow(context.Background(), sql).Scan(&n); e != nil || n != want {
		t.Fatalf("%s got %d want %d err %v", sql, n, want, e)
	}
}
func enqueue(t *testing.T, p *pgxpool.Pool, proj, kind string, day time.Time) {
	t.Helper()
	tx, e := p.Begin(context.Background())
	if e != nil {
		t.Fatal(e)
	}
	defer tx.Rollback(context.Background())
	if _, e = scheduler.Enqueue(context.Background(), tx, proj, kind, day, false); e != nil {
		t.Fatal(e)
	}
	if e = tx.Commit(context.Background()); e != nil {
		t.Fatal(e)
	}
}
func TestPostgresClaimRecovery(t *testing.T) {
	p := database(t)
	ctx := context.Background()
	day := scheduler.Day(time.Now())
	enqueue(t, p, project, scheduler.DailySnapshot, day)
	enqueue(t, p, project, scheduler.AIHealth, day)
	var wg sync.WaitGroup
	jobs := make(chan *Job, 2)
	errs := make(chan error, 2)
	for _, id := range []string{"a", "b"} {
		wg.Add(1)
		go func(id string) { defer wg.Done(); j, e := Claim(ctx, p, id, time.Minute, 4); jobs <- j; errs <- e }(id)
	}
	wg.Wait()
	close(jobs)
	close(errs)
	for e := range errs {
		if e != nil {
			t.Fatal(e)
		}
	}
	var first *Job
	for j := range jobs {
		if j != nil {
			if first != nil {
				t.Fatal("project overlap")
			}
			first = j
		}
	}
	if first == nil {
		t.Fatal("no claim")
	}
	count(t, p, "SELECT count(*) FROM execution_attempts", 1)
	exec(t, p, "UPDATE execution_jobs SET available_at=clock_timestamp()+interval '1 day' WHERE status='pending'")
	bad := first.Lease
	bad.Owner = "wrong"
	if ok, e := Heartbeat(ctx, p, bad, time.Minute); e != nil || ok {
		t.Fatal(ok, e)
	}
	if ok, e := Heartbeat(ctx, p, first.Lease, time.Minute); e != nil || !ok {
		t.Fatal(ok, e)
	}
	tx, e := trackedBegin(t, p, ctx)
	if e != nil {
		t.Fatal(e)
	}
	if e = CompleteTx(ctx, tx, bad, "succeeded", "", ""); !errors.Is(e, ErrLease) {
		t.Fatal(e)
	}
	tx.Rollback(ctx)
	exec(t, p, "UPDATE execution_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=$1::uuid", first.ID)
	tx, e = trackedBegin(t, p, ctx)
	if e != nil {
		t.Fatal(e)
	}
	if n, e := RecoverTx(ctx, tx, 10, 0); e != nil || n != 1 {
		t.Fatal(n, e)
	}
	if e = tx.Commit(ctx); e != nil {
		t.Fatal(e)
	}
	second, e := Claim(ctx, p, "b", time.Minute, 4)
	if e != nil || second == nil {
		t.Fatal(second, e)
	}
	if second.ID != first.ID || second.Attempt != 2 || second.Lease.Token == first.Lease.Token {
		t.Fatal(second)
	}
	tx, e = trackedBegin(t, p, ctx)
	if e != nil {
		t.Fatal(e)
	}
	if e = CompleteTx(ctx, tx, first.Lease, "succeeded", "", ""); !errors.Is(e, ErrLease) {
		t.Fatal(e)
	}
	tx.Rollback(ctx)
	tx, e = trackedBegin(t, p, ctx)
	if e != nil {
		t.Fatal(e)
	}
	if e = CompleteTx(ctx, tx, second.Lease, "failed", "provider_timeout", ""); e != nil {
		t.Fatal(e)
	}
	if ok, e := RetryTx(ctx, tx, second.ID, 0); e != nil || !ok {
		t.Fatal(ok, e)
	}
	if e = tx.Commit(ctx); e != nil {
		t.Fatal(e)
	}
	third, e := Claim(ctx, p, "c", time.Minute, 4)
	if e != nil || third == nil || third.Attempt != 3 {
		t.Fatal(third, e)
	}
	exec(t, p, "UPDATE execution_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=$1::uuid", third.ID)
	tx, e = trackedBegin(t, p, ctx)
	if e != nil {
		t.Fatal(e)
	}
	if _, e = RecoverTx(ctx, tx, 10, 0); e != nil {
		t.Fatal(e)
	}
	if e = tx.Commit(ctx); e != nil {
		t.Fatal(e)
	}
	count(t, p, "SELECT count(*) FROM execution_jobs WHERE error_code='retry_exhausted'", 1)
	count(t, p, "SELECT count(*) FROM execution_attempts WHERE finished_at IS NOT NULL", 3)
}
func worker(p *pgxpool.Pool) *Worker {
	return &Worker{Pool: p, Store: &store.Store{}, Options: DefaultOptions("test-worker")}
}
func TestPostgresWorkerMaintenance(t *testing.T) {
	p := database(t)
	ctx := context.Background()
	w := worker(p)
	day := scheduler.Day(time.Now())
	exec(t, p, "INSERT INTO sprints(id,project_id,name,status) VALUES(gen_random_uuid(),$1::uuid,'Daily','active')", project)
	enqueue(t, p, project, scheduler.DailySnapshot, day)
	if n, e := w.PollOnce(ctx); e != nil || n != 1 {
		t.Fatal(n, e)
	}
	count(t, p, "SELECT count(*) FROM sprint_snapshots", 1)
	count(t, p, "SELECT count(*) FROM execution_jobs WHERE status='succeeded'", 1)
	enqueue(t, p, project, scheduler.AIHealth, day)
	w.Options.Maintenance.Generate = func(ctx context.Context, m []ai.Message, n int) (ai.Completion, error) {
		return ai.Completion{Content: `{"risks":[{"severity":"high","title":"Risk"}]}`}, nil
	}
	if n, e := w.PollOnce(ctx); e != nil || n != 1 {
		t.Fatal(n, e)
	}
	count(t, p, "SELECT count(*) FROM notifications", 1)
	enqueue(t, p, project, scheduler.AIHealth, day.AddDate(0, 0, 1))
	exec(t, p, "ALTER TABLE execution_attempts ADD CONSTRAINT test_fail_success CHECK(status<>'succeeded') NOT VALID")
	if _, e := w.PollOnce(ctx); e == nil {
		t.Fatal("completion constraint did not fail")
	}
	count(t, p, "SELECT count(*) FROM notifications", 1)
	count(t, p, "SELECT count(*) FROM execution_jobs WHERE status='failed'", 1)
	exec(t, p, `INSERT INTO execution_jobs(id,project_id,action,idempotency_key,payload,lineage_status,status,cancel_requested,attempt_count,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,'scheduled_task','unsupported','{"kind":"unknown_kind"}','system','pending',false,0,now(),now())`, project)
	if n, e := w.PollOnce(ctx); e != nil || n != 0 {
		t.Fatal(n, e)
	}
	unsupported, e := Unsupported(ctx, p)
	if e != nil || unsupported["scheduled_task:unknown_kind"] != 1 {
		t.Fatal(unsupported, e)
	}
}
func TestFailureClasses(t *testing.T) {
	if FailureClass("provider_timeout") != "transient" || FailureClass("provider_auth") != "permanent" || FailureClass("unknown") != "unknown" {
		t.Fatal("classification")
	}
}
