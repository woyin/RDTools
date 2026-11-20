package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/migrate"
	"github.com/woyin/RDTools/backend-go/internal/scheduler"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

const maintenanceProject = "00000000-0000-0000-0000-000000000001"

func maintenanceDB(t *testing.T) (context.Context, *pgx.Conn) {
	t.Helper()
	url := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if url == "" {
		t.Skip("RDTOOLS_TEST_DATABASE_URL not set; isolated PostgreSQL maintenance test skipped")
	}
	ctx := context.Background()
	c, e := pgx.Connect(ctx, url)
	if e != nil {
		t.Fatal(e)
	}
	schema := fmt.Sprintf("maintenance_test_%d", time.Now().UnixNano())
	q := pgx.Identifier{schema}.Sanitize()
	if _, e = c.Exec(ctx, "CREATE SCHEMA "+q); e != nil {
		c.Close(ctx)
		t.Fatal(e)
	}
	t.Cleanup(func() {
		c.Exec(ctx, "ROLLBACK")
		if _, e := c.Exec(ctx, "DROP SCHEMA "+q+" CASCADE"); e != nil {
			t.Error(e)
		}
		c.Close(ctx)
	})
	if _, e = migrate.Run(ctx, c, schema, "up", "head"); e != nil {
		t.Fatal(e)
	}
	if _, e = c.Exec(ctx, "SET search_path TO "+q); e != nil {
		t.Fatal(e)
	}
	maintenanceExec(t, ctx, c, `INSERT INTO users(id,username,email,is_active,role) VALUES('00000000-0000-0000-0000-000000000001','maintenance','maintenance',true,'admin');INSERT INTO projects(id,name,key,status,owner_id) SELECT id,'Project','M','active',id FROM users;`)
	return ctx, c
}

type maintenanceExecer interface {
	Exec(context.Context, string, ...any) (pgconn.CommandTag, error)
}

func maintenanceExec(t *testing.T, ctx context.Context, q maintenanceExecer, sql string, args ...any) {
	t.Helper()
	if _, e := q.Exec(ctx, sql, args...); e != nil {
		t.Fatal(e)
	}
}
func maintenanceCount(t *testing.T, ctx context.Context, q interface {
	QueryRow(context.Context, string, ...any) pgx.Row
}, sql string, want int) {
	t.Helper()
	var got int
	if e := q.QueryRow(ctx, sql).Scan(&got); e != nil || got != want {
		t.Fatalf("%s: got %d want %d err %v", sql, got, want, e)
	}
}
func TestPostgresScheduledMaintenance(t *testing.T) {
	ctx, c := maintenanceDB(t)
	s := &Store{}
	now := time.Date(2026, 9, 28, 0, 0, 0, 0, time.UTC)
	maintenanceExec(t, ctx, c, `INSERT INTO sprints(id,project_id,name,status) SELECT '00000000-0000-0000-0000-000000000101',id,'Active','active' FROM users;
 INSERT INTO workflow_statuses(id,project_id,key,name,category,position,is_active,is_system) SELECT gen_random_uuid(),id,'custom_done','Custom','done',100,true,false FROM users;
 INSERT INTO work_items(id,project_id,title,type,status,priority,clarification_questions,number,rank,story_points,remaining_estimate) SELECT '00000000-0000-0000-0000-000000000201',id,'Done','task','custom_done','high','[]',1,'000001',3.5,2 FROM users;
 INSERT INTO work_items(id,project_id,title,type,status,priority,clarification_questions,number,rank,story_points,remaining_estimate) SELECT '00000000-0000-0000-0000-000000000202',id,'Open','task','in_progress','medium','[]',2,'000002',2,4 FROM users;
 INSERT INTO sprint_items(id,sprint_id,work_item_id) SELECT gen_random_uuid(),'00000000-0000-0000-0000-000000000101',id FROM work_items;
 INSERT INTO project_learned_constraints(id,project_id,category,constraint_text,status) SELECT gen_random_uuid(),id,'code_style','Use small functions','active' FROM users;`)
	tx, e := c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	defer tx.Rollback(ctx)
	if n, e := s.TakeDailySnapshotsTx(ctx, tx, maintenanceProject, now); e != nil || n != 1 {
		t.Fatal(n, e)
	}
	maintenanceCount(t, ctx, tx, "SELECT completed_items FROM sprint_snapshots", 1)
	maintenanceCount(t, ctx, tx, "SELECT remaining_hours::integer FROM sprint_snapshots", 4)
	if n, e := s.TakeDailySnapshotsTx(ctx, tx, maintenanceProject, now); e != nil || n != 0 {
		t.Fatal(n, e)
	}
	tx.Rollback(ctx)
	maintenanceCount(t, ctx, c, "SELECT count(*) FROM sprint_snapshots", 0)
	tx, e = c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	if _, e = scheduler.Enqueue(ctx, tx, maintenanceProject, scheduler.DailySnapshot, now, false); e != nil {
		t.Fatal(e)
	}
	maintenanceExec(t, ctx, tx, "UPDATE execution_jobs SET status='running',lease_token='00000000-0000-0000-0000-000000000901',lease_owner='worker',lease_expires_at=now()+interval '1 hour'")
	var id string
	if e = tx.QueryRow(ctx, "SELECT id::text FROM execution_jobs").Scan(&id); e != nil {
		t.Fatal(e)
	}
	lease := ScheduledLease{id, "00000000-0000-0000-0000-000000000901", "worker"}
	out, e := s.HandleScheduledTask(ctx, tx, lease, MaintenanceOptions{})
	if e != nil || out.Snapshots != 1 {
		t.Fatal(out, e)
	}
	maintenanceExec(t, ctx, tx, "UPDATE execution_jobs SET status='succeeded'")
	if e = tx.Commit(ctx); e != nil {
		t.Fatal(e)
	}
	maintenanceCount(t, ctx, c, "SELECT count(*) FROM sprint_snapshots", 1)
	tx, e = c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	if _, e = s.HandleScheduledTask(ctx, tx, lease, MaintenanceOptions{}); e == nil {
		t.Fatal("completed lease accepted")
	}
	tx.Rollback(ctx)
	tx, e = c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	generate := func(ctx context.Context, msg []ai.Message, max int) (ai.Completion, error) {
		if !strings.Contains(msg[0].Content, "Use small functions") || !strings.Contains(msg[0].Content, "statistics") {
			t.Fatal("missing health context")
		}
		return ai.Completion{Content: `{"risks":[{"severity":"high","title":"Risk","description":"d","recommendation":"r"},{"severity":"CRITICAL","description":"Fallback"},{"severity":"low"},"bad"]}`}, nil
	}
	n, e := s.RunDailyHealthTx(ctx, tx, maintenanceProject, generate)
	if e != nil || n != 2 {
		t.Fatal(n, e)
	}
	tx.Rollback(ctx)
	maintenanceCount(t, ctx, c, "SELECT count(*) FROM notifications", 0)
	tx, e = c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	n, e = s.RunDailyHealthTx(ctx, tx, maintenanceProject, generate)
	if e != nil || n != 2 {
		t.Fatal(n, e)
	}
	if e = tx.Commit(ctx); e != nil {
		t.Fatal(e)
	}
	maintenanceCount(t, ctx, c, "SELECT count(*) FROM notifications WHERE recipient_id IS NULL AND channel_id IS NULL AND status='pending'", 2)
	tx, e = c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	if _, e = s.RunDailyHealthTx(ctx, tx, maintenanceProject, nil); e == nil {
		t.Fatal("missing client succeeded")
	}
	tx.Rollback(ctx)
	tx, e = c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	dedupe := "test-automation"
	raw, _ := json.Marshal(scheduler.Payload{Kind: scheduler.AIAutomation, ProjectID: maintenanceProject, ScheduledFor: now, DedupeKey: dedupe})
	maintenanceExec(t, ctx, tx, `INSERT INTO execution_jobs(id,project_id,action,idempotency_key,payload,lineage_status,status,cancel_requested,attempt_count,lease_token,lease_owner,lease_expires_at,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,'scheduled_task',$2,$3,'system','running',false,0,$4::uuid,'worker',now()+interval '1 hour',now(),now())`, maintenanceProject, scheduler.AutomationKey(dedupe), string(raw), lease.Token)
	if e = tx.QueryRow(ctx, "SELECT id::text FROM execution_jobs WHERE idempotency_key=$1", scheduler.AutomationKey(dedupe)).Scan(&lease.JobID); e != nil {
		t.Fatal(e)
	}
	if _, e = s.HandleScheduledTask(ctx, tx, lease, MaintenanceOptions{}); !errors.Is(e, ErrAutomationNotImplemented) {
		t.Fatal(e)
	}
	tx.Rollback(ctx)
}
func TestWorkspaceBoundary(t *testing.T) {
	root := t.TempDir()
	outside := t.TempDir()
	id := "a"
	for _, p := range []string{root, filepath.Join(root, "run-b"), filepath.Join(root, "nested", "run-a"), outside, "run-a"} {
		if _, e := workspaceChild(root, p, id); e == nil {
			t.Fatal("unsafe path", p)
		}
	}
	child := "run-a"
	if e := os.Symlink(outside, filepath.Join(root, child)); e != nil {
		t.Fatal(e)
	}
	if _, e := removeWorkspace(root, child); e == nil {
		t.Fatal("symlink accepted")
	}
	if _, e := os.Stat(outside); e != nil {
		t.Fatal(e)
	}
	os.Remove(filepath.Join(root, child))
	if outcome, e := removeWorkspace(root, child); e != nil || outcome != "missing" {
		t.Fatal(outcome, e)
	}
	if e := os.Mkdir(filepath.Join(root, child), 0700); e != nil {
		t.Fatal(e)
	}
	if outcome, e := removeWorkspace(root, child); e != nil || outcome != "deleted" {
		t.Fatal(outcome, e)
	}
}
