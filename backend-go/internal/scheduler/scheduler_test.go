package scheduler

import (
	"context"
	"encoding/json"
	"fmt"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/migrate"
	"os"
	"testing"
	"time"
)

func TestWindowsAndValidation(t *testing.T) {
	now := time.Date(2026, 9, 29, 0, 7, 4, 5, time.FixedZone("east", 8*3600))
	if got := Day(now).Format(time.RFC3339); got != "2026-09-28T00:00:00Z" {
		t.Fatal(got)
	}
	window := SweepWindow(now)
	if window.Format(time.RFC3339) != "2026-09-28T16:00:00Z" {
		t.Fatal(window)
	}
	for _, kind := range []string{DailySnapshot, AIHealth, WorkspaceSweep} {
		w := Day(now)
		if kind == WorkspaceSweep {
			w = window
		}
		key, e := Key("p", kind, w)
		if e != nil {
			t.Fatal(e)
		}
		raw, _ := json.Marshal(Payload{Kind: kind, ProjectID: "p", ScheduledFor: w})
		if _, e = Validate("p", key, raw); e != nil {
			t.Fatal(e)
		}
		if _, e = Validate("q", key, raw); e == nil {
			t.Fatal("scope")
		}
		if _, e = Validate("p", key+"x", raw); e == nil {
			t.Fatal("key")
		}
		raw, _ = json.Marshal(Payload{Kind: kind, ProjectID: "p", ScheduledFor: w.Add(time.Second)})
		if _, e = Validate("p", key, raw); e == nil {
			t.Fatal("alignment")
		}
	}
	if _, e := Key("p", AIAutomation, now); e == nil {
		t.Fatal("automation uses source keys")
	}
	raw, _ := json.Marshal(Payload{Kind: AIAutomation, ProjectID: "p", ScheduledFor: now, DedupeKey: "source"})
	if _, e := Validate("p", AutomationKey("source"), raw); e != nil {
		t.Fatal(e)
	}
	for _, raw := range []string{`null`, `[]`, `{}`, `{"kind":"ai_health","project_id":"p","scheduled_for":"2026-09-28T00:00:00"}`} {
		if _, e := Validate("p", "", []byte(raw)); e == nil {
			t.Fatal(raw)
		}
	}
}
func TestPostgresScheduler(t *testing.T) {
	url := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if url == "" {
		t.Skip("RDTOOLS_TEST_DATABASE_URL not set; isolated PostgreSQL test skipped")
	}
	ctx := context.Background()
	c, e := pgx.Connect(ctx, url)
	if e != nil {
		t.Fatal(e)
	}
	defer c.Close(ctx)
	schema := fmt.Sprintf("scheduler_test_%d", time.Now().UnixNano())
	q := pgx.Identifier{schema}.Sanitize()
	if _, e = c.Exec(ctx, "CREATE SCHEMA "+q); e != nil {
		t.Fatal(e)
	}
	defer c.Exec(ctx, "DROP SCHEMA "+q+" CASCADE")
	if _, e = migrate.Run(ctx, c, schema, "up", "head"); e != nil {
		t.Fatal(e)
	}
	if _, e = c.Exec(ctx, "SET search_path TO "+q); e != nil {
		t.Fatal(e)
	}
	_, e = c.Exec(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES('00000000-0000-0000-0000-000000000001','scheduler','scheduler',true,'admin');INSERT INTO projects(id,name,key,status,owner_id) SELECT id,'Active','S','active',id FROM users;INSERT INTO projects(id,name,key,status,owner_id) SELECT '00000000-0000-0000-0000-000000000002','Inactive','I','archived',id FROM users;
 INSERT INTO automation_rules(id,project_id,name,trigger,action,action_config,is_active,version,created_by_id) SELECT '00000000-0000-0000-0000-000000000003',id,'Weekly','weekly_schedule','generate_ai_draft','{"kind":"weekly_report"}',true,2,id FROM users;`)
	if e != nil {
		t.Fatal(e)
	}
	other, e := pgx.Connect(ctx, url)
	if e != nil {
		t.Fatal(e)
	}
	defer other.Close(ctx)
	if _, e = other.Exec(ctx, "SET search_path TO "+q); e != nil {
		t.Fatal(e)
	}
	now := time.Date(2026, 9, 28, 10, 7, 0, 0, time.UTC)
	tx, e := c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	defer tx.Rollback(ctx)
	n, e := TickTx(ctx, tx, now, 3)
	if e != nil || n != 10 {
		t.Fatal(n, e)
	}
	loser, e := other.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	n, e = TickTx(ctx, loser, now, 3)
	if e != nil || n != 0 {
		t.Fatal("lock loser", n, e)
	}
	loser.Rollback(ctx)
	if e = tx.Commit(ctx); e != nil {
		t.Fatal(e)
	}
	n, e = Tick(ctx, other, now, 3)
	if e != nil || n != 0 {
		t.Fatal("dedup", n, e)
	}
	var count int
	if e = c.QueryRow(ctx, "SELECT count(*) FROM execution_jobs").Scan(&count); e != nil || count != 10 {
		t.Fatal(count, e)
	}
	if e = c.QueryRow(ctx, "SELECT count(*) FROM automation_runs WHERE status='pending' AND rule_version=2 AND source_ref='weekly_report:2026-09-21:2026-09-27'").Scan(&count); e != nil || count != 1 {
		t.Fatal(count, e)
	}
	var raw []byte
	var project, key string
	if e = c.QueryRow(ctx, "SELECT project_id::text,idempotency_key,payload FROM execution_jobs WHERE payload->>'kind'='ai_automation'").Scan(&project, &key, &raw); e != nil {
		t.Fatal(e)
	}
	if _, e = Validate(project, key, raw); e != nil {
		t.Fatal(e)
	}
	n, e = Tick(ctx, c, now.Add(15*time.Minute), 3)
	if e != nil || n != 1 {
		t.Fatal("next window", n, e)
	}
	// A failure anywhere in a tick leaves no partial intents on rollback.
	tx, e = c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	_, e = tx.Exec(ctx, "UPDATE automation_rules SET action_config='{}'")
	if e != nil {
		t.Fatal(e)
	}
	if _, e = TickTx(ctx, tx, now.Add(30*time.Minute), 3); e == nil {
		t.Fatal("invalid rule silently succeeded")
	}
	tx.Rollback(ctx)
	if e = c.QueryRow(ctx, "SELECT count(*) FROM execution_jobs").Scan(&count); e != nil || count != 11 {
		t.Fatal("partial tick", count, e)
	}
	// A standalone preexisting run conflict rolls back only its new job.
	tx, e = c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	_, e = tx.Exec(ctx, "UPDATE automation_runs SET job_id=NULL;DELETE FROM execution_jobs WHERE payload->>'kind'='ai_automation'")
	if e != nil {
		t.Fatal(e)
	}
	if e = tx.Commit(ctx); e != nil {
		t.Fatal(e)
	}
	n, e = Tick(ctx, c, now, 3)
	if e != nil || n != 0 {
		t.Fatal("run conflict", n, e)
	}
	if e = c.QueryRow(ctx, "SELECT count(*) FROM execution_jobs WHERE payload->>'kind'='ai_automation'").Scan(&count); e != nil || count != 0 {
		t.Fatal("dangling job", count, e)
	}
}
