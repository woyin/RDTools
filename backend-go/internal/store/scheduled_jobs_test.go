package store

import (
	"context"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/scheduler"
	"strings"
	"testing"
	"time"
)

func TestPostgresMaintenanceLeaseFencing(t *testing.T) {
	ctx, c := maintenanceDB(t)
	s := &Store{}
	now := scheduler.Day(time.Now())
	tx, e := c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	if _, e = scheduler.Enqueue(ctx, tx, maintenanceProject, scheduler.AIHealth, now, false); e != nil {
		t.Fatal(e)
	}
	maintenanceExec(t, ctx, tx, "UPDATE execution_jobs SET status='running',lease_token='00000000-0000-0000-0000-000000000901',lease_owner='worker',lease_expires_at=clock_timestamp()+interval '1 hour'")
	var id string
	if e = tx.QueryRow(ctx, "SELECT id::text FROM execution_jobs").Scan(&id); e != nil {
		t.Fatal(e)
	}
	if e = tx.Commit(ctx); e != nil {
		t.Fatal(e)
	}
	lease := ScheduledLease{id, "00000000-0000-0000-0000-000000000901", "worker"}
	calls := 0
	generate := func(ctx context.Context, msg []ai.Message, max int) (ai.Completion, error) {
		calls++
		return ai.Completion{Content: `{"risks":[{"severity":"high","title":"Risk"}]}`}, nil
	}
	for _, change := range []string{"lease_owner='other'", "lease_expires_at=clock_timestamp()-interval '1 second'", "cancel_requested=true"} {
		tx, e = c.Begin(ctx)
		if e != nil {
			t.Fatal(e)
		}
		maintenanceExec(t, ctx, tx, "UPDATE execution_jobs SET "+change)
		if _, e = s.HandleScheduledTask(ctx, tx, lease, MaintenanceOptions{Generate: generate}); e == nil {
			t.Fatal("bad lease accepted", change)
		}
		tx.Rollback(ctx)
	}
	if calls != 0 {
		t.Fatal("called AI without valid lease")
	}
	tx, e = c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	expiring := func(ctx context.Context, msg []ai.Message, max int) (ai.Completion, error) {
		maintenanceExec(t, ctx, tx, "UPDATE execution_jobs SET lease_expires_at=clock_timestamp()-interval '1 second'")
		return generate(ctx, msg, max)
	}
	if _, e = s.HandleScheduledTask(ctx, tx, lease, MaintenanceOptions{Generate: expiring}); e == nil || !strings.Contains(e.Error(), "expired") {
		t.Fatal("expired lease completed", e)
	}
	tx.Rollback(ctx)
	maintenanceCount(t, ctx, c, "SELECT count(*) FROM notifications", 0)
	tx, e = c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	maintenanceExec(t, ctx, tx, `UPDATE execution_jobs SET payload=json_build_object('kind','ai_health','project_id',$1::text,'scheduled_for','2026-09-28T00:00:00Z')`, "00000000-0000-0000-0000-000000000002")
	if _, e = s.HandleScheduledTask(ctx, tx, lease, MaintenanceOptions{Generate: generate}); e == nil {
		t.Fatal("cross project payload accepted")
	}
	tx.Rollback(ctx)
	tx, e = c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	out, e := s.HandleScheduledTask(ctx, tx, lease, MaintenanceOptions{Generate: generate})
	if e != nil || out.Alerts != 1 {
		t.Fatal(out, e)
	}
	maintenanceExec(t, ctx, tx, "UPDATE execution_jobs SET status='succeeded'")
	if e = tx.Commit(ctx); e != nil {
		t.Fatal(e)
	}
	maintenanceCount(t, ctx, c, "SELECT count(*) FROM notifications", 1)
}
