package store

import (
	"errors"
	"github.com/woyin/RDTools/backend-go/internal/scheduler"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestPostgresSweepGuardsBeforeDeletion(t *testing.T) {
	ctx, c := maintenanceDB(t)
	s := &Store{}
	root := t.TempDir()
	run := "00000000-0000-0000-0000-000000000011"
	path := filepath.Join(root, "run-"+run)
	if e := os.Mkdir(path, 0700); e != nil {
		t.Fatal(e)
	}
	now := time.Now().UTC()
	o := MaintenanceOptions{Now: now, WorkspaceRoot: root, ApprovalWindow: 24 * time.Hour, TerminalWindow: time.Hour}
	maintenanceExec(t, ctx, c, `INSERT INTO agent_runs(id,project_id,user_id,goal,status,step_count,attempt,workspace_path,created_at,finished_at) VALUES($1::uuid,$2::uuid,$2::uuid,'guard','completed',0,1,$3,$4,$4)`, run, maintenanceProject, path, now.Add(-48*time.Hour))
	tx, e := c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	sentinel := errors.New("lost lease")
	if _, e = s.sweepWorkspacesTx(ctx, tx, maintenanceProject, o, func() error { return sentinel }); !errors.Is(e, sentinel) {
		t.Fatal(e)
	}
	tx.Rollback(ctx)
	if _, e = os.Stat(path); e != nil {
		t.Fatal("guard allowed deletion", e)
	}
	tx, e = c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	maintenanceExec(t, ctx, tx, "ALTER TABLE audit_logs ADD CONSTRAINT test_reject_sweep CHECK(action NOT IN('workspace_sweep','workspace_delete_pending'))")
	if _, e = s.SweepWorkspacesTx(ctx, tx, maintenanceProject, o); e == nil {
		t.Fatal("audit failure swallowed")
	}
	tx.Rollback(ctx)
	if _, e = os.Stat(path); e != nil {
		t.Fatal("deleted before audit", e)
	}
	tx, e = c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	if _, e = scheduler.Enqueue(ctx, tx, maintenanceProject, scheduler.WorkspaceSweep, scheduler.SweepWindow(now), false); e != nil {
		t.Fatal(e)
	}
	lease := ScheduledLease{Token: "00000000-0000-0000-0000-000000000901", Owner: "worker"}
	maintenanceExec(t, ctx, tx, "UPDATE execution_jobs SET status='running',lease_token=$1::uuid,lease_owner=$2,lease_expires_at=clock_timestamp()+interval '1 hour'", lease.Token, lease.Owner)
	if e = tx.QueryRow(ctx, "SELECT id::text FROM execution_jobs").Scan(&lease.JobID); e != nil {
		t.Fatal(e)
	}
	out, e := s.HandleScheduledTask(ctx, tx, lease, o)
	if e != nil || out.Sweep == nil || out.Sweep.PendingDirs != 1 {
		t.Fatal(out, e)
	}
	maintenanceExec(t, ctx, tx, "UPDATE execution_jobs SET status='succeeded'")
	if e = tx.Commit(ctx); e != nil {
		t.Fatal(e)
	}
	drained, err := s.DrainWorkspaceDeletions(ctx, maintenancePool(t, ctx, c), maintenanceProject, root, 100)
	if err != nil || drained.DeletedDirs != 1 {
		t.Fatal(drained, err)
	}
	if _, e = os.Stat(path); !os.IsNotExist(e) {
		t.Fatal(e)
	}
	maintenanceCount(t, ctx, c, "SELECT count(*) FROM audit_logs WHERE action='workspace_sweep'", 1)
}
