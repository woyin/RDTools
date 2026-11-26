package migrate

import (
	"context"
	"github.com/jackc/pgx/v5"
	"testing"
	"time"
)

func TestPostgresMutex(t *testing.T) {
	ctx, c, schema := testDB(t)
	other, e := pgx.ConnectConfig(ctx, c.Config())
	if e != nil {
		t.Fatal(e)
	}
	defer other.Close(ctx)
	lockID := advisoryLockID(schema)
	if _, e = c.Exec(ctx, "SELECT pg_advisory_lock($1)", lockID); e != nil {
		t.Fatal(e)
	}
	defer c.Exec(ctx, "SELECT pg_advisory_unlock($1)", lockID)
	short, cancel := context.WithTimeout(ctx, 100*time.Millisecond)
	defer cancel()
	if _, e = Run(short, other, schema, "up", "head"); e == nil {
		t.Fatal("migration ignored advisory lock")
	}
	var exists bool
	if e = c.QueryRow(ctx, "SELECT to_regclass('alembic_version') IS NOT NULL").Scan(&exists); e != nil || exists {
		t.Fatal("blocked migration wrote state", exists, e)
	}
}
func TestPostgres0016Through0020(t *testing.T) {
	ctx, c, schema := testDB(t)
	_, e := c.Exec(ctx, `CREATE TABLE work_items(reporter_id UUID);CREATE TABLE intake_sources(created_by_id UUID);CREATE TABLE releases(owner_id UUID);CREATE TABLE release_items(owner_id UUID);CREATE TABLE test_runs(sprint_id UUID,release_id UUID,owner_id UUID);CREATE TABLE test_run_results(executed_by_id UUID);CREATE TABLE agent_runs(id UUID);CREATE TABLE approval_requests(id UUID);CREATE TABLE alembic_version(version_num VARCHAR(32) PRIMARY KEY);INSERT INTO alembic_version VALUES ('20260713_0015');CREATE INDEX ix_work_items_reporter_id ON work_items(reporter_id);`)
	if e != nil {
		t.Fatal(e)
	}
	if _, e = Run(ctx, c, schema, "up", "20260729_0020"); e != nil {
		t.Fatal(e)
	}
	var n int
	if e = c.QueryRow(ctx, "SELECT count(*) FROM pg_indexes WHERE schemaname=$1", schema).Scan(&n); e != nil || n != 9 {
		t.Fatal(n, e)
	}
	// 0017 intentionally skips absent legacy tables/columns, as Alembic does.
	// The Go 0017 bug fix also permits downgrade of this sparse fixture.
	if _, e = Run(ctx, c, schema, "down", "20260713_0017"); e != nil {
		t.Fatal(e)
	}
	if _, e = Run(ctx, c, schema, "down", "20260713_0016"); e != nil {
		t.Fatal(e)
	}
	if _, e = Run(ctx, c, schema, "down", "20260713_0015"); e != nil {
		t.Fatal(e)
	}
}
