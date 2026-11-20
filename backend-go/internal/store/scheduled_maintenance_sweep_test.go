package store

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestPostgresWorkspaceSweep(t *testing.T) {
	ctx, c := maintenanceDB(t)
	s := &Store{}
	root := t.TempDir()
	outside := t.TempDir()
	now := time.Now().UTC()
	o := MaintenanceOptions{Now: now, WorkspaceRoot: root, ApprovalWindow: 24 * time.Hour, TerminalWindow: time.Hour}
	runID := func(n int) string { return fmt.Sprintf("00000000-0000-0000-0000-%012d", n) }
	path := func(n int) string { return filepath.Join(root, "run-"+runID(n)) }
	for _, n := range []int{11, 12, 13, 14, 15, 17, 18, 22, 23} {
		if e := os.Mkdir(path(n), 0700); e != nil {
			t.Fatal(e)
		}
	}
	if e := os.Symlink(outside, path(16)); e != nil {
		t.Fatal(e)
	}
	maintenanceExec(t, ctx, c, `INSERT INTO approval_requests(id,project_id,requester_id,title,status,entity_type) VALUES('00000000-0000-0000-0000-000000000101',$1::uuid,$1::uuid,'stale','pending','custom'),('00000000-0000-0000-0000-000000000102',$1::uuid,$1::uuid,'terminal pending','pending','custom')`, maintenanceProject)
	for _, n := range []int{11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22} {
		status := "completed"
		p := path(n)
		var approval any
		if n == 11 {
			status = "awaiting_approval"
			approval = runID(101)
		}
		if n == 12 {
			approval = runID(102)
		}
		if n == 19 {
			p = outside
		}
		if n == 20 {
			p = root
		}
		maintenanceExec(t, ctx, c, `INSERT INTO agent_runs(id,project_id,user_id,goal,status,step_count,attempt,workspace_path,approval_request_id,created_at,finished_at) VALUES($1::uuid,$2::uuid,$2::uuid,'sweep',$3,0,1,$4,$5::uuid,$6,$6)`, runID(n), maintenanceProject, status, p, approval, now.Add(-48*time.Hour))
	}
	// Recent terminal and running runs are never candidates.
	maintenanceExec(t, ctx, c, "UPDATE agent_runs SET finished_at=$1 WHERE id=$2::uuid", now, runID(17))
	maintenanceExec(t, ctx, c, "UPDATE agent_runs SET status='running' WHERE id=$1::uuid", runID(18))
	// Protect a live lease, and conservatively an expired recoverable lease.
	for _, n := range []int{13, 14} {
		expiry := now.Add(time.Hour)
		if n == 14 {
			expiry = now.Add(-time.Hour)
		}
		maintenanceExec(t, ctx, c, `INSERT INTO execution_jobs(id,project_id,action,payload,agent_run_id,lineage_status,status,lease_token,lease_owner,lease_expires_at,cancel_requested,attempt_count,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,'agent_run','{}',$2::uuid,'bound','running',gen_random_uuid(),'worker',$3,false,1,now(),now())`, maintenanceProject, runID(n), expiry)
	}
	maintenanceExec(t, ctx, c, `WITH j AS (INSERT INTO execution_jobs(id,project_id,action,payload,lineage_status,status,cancel_requested,attempt_count,lease_token,lease_owner,lease_expires_at,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,'scheduled_task','{}','system','running',false,1,gen_random_uuid(),'other-worker',now()+interval '1 hour',now(),now()) RETURNING id,lease_token) INSERT INTO execution_attempts(id,job_id,attempt,lease_token,status,workspace_path,created_at,updated_at) SELECT gen_random_uuid(),id,1,lease_token,'running',$2,now(),now() FROM j`, maintenanceProject, path(22))
	maintenanceExec(t, ctx, c, `INSERT INTO projects(id,name,key,status,owner_id) VALUES('00000000-0000-0000-0000-000000000002','Other','OTHER','active',$1::uuid)`, maintenanceProject)
	maintenanceExec(t, ctx, c, `INSERT INTO agent_runs(id,project_id,user_id,goal,status,step_count,attempt,workspace_path,created_at,finished_at) VALUES('00000000-0000-0000-0000-000000000023','00000000-0000-0000-0000-000000000002',$1::uuid,'Other','completed',0,1,$2,$3,$3)`, maintenanceProject, path(23), now.Add(-48*time.Hour))
	tx, e := c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	stats, e := s.SweepWorkspacesTx(ctx, tx, maintenanceProject, o)
	if e != nil {
		tx.Rollback(context.Background())
		t.Fatal(e)
	}
	if stats.AutoRejected != 1 || stats.PendingDirs != 3 || stats.DeletedDirs != 0 || stats.MissingDirs != 0 || stats.Protected != 3 || stats.Unsafe != 3 || stats.DeleteErrors != 0 {
		tx.Rollback(ctx)
		t.Fatal(stats)
	}
	if e = tx.Commit(ctx); e != nil {
		t.Fatal(e)
	}
	maintenanceCount(t, ctx, c, "SELECT count(*) FROM approval_requests WHERE status='rejected'", 1)
	maintenanceCount(t, ctx, c, "SELECT count(*) FROM audit_logs WHERE action='workspace_delete_pending'", 3)
	pool := maintenancePool(t, ctx, c)
	drained, err := s.DrainWorkspaceDeletions(ctx, pool, maintenanceProject, root, 100)
	if err != nil || drained.DeletedDirs != 2 || drained.MissingDirs != 1 {
		t.Fatal(drained, err)
	}
	for _, n := range []int{12, 13, 14, 16, 17, 18, 22, 23} {
		if _, e = os.Lstat(path(n)); e != nil {
			t.Fatal("protected path removed", n, e)
		}
	}
	if _, e = os.Stat(outside); e != nil {
		t.Fatal("outside removed", e)
	}
	for _, n := range []int{11, 15} {
		if _, e = os.Stat(path(n)); !os.IsNotExist(e) {
			t.Fatal("workspace remains", n, e)
		}
	}
	tx, e = c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	stats, e = s.SweepWorkspacesTx(ctx, tx, maintenanceProject, o)
	if e != nil {
		t.Fatal(e)
	}
	if stats.AutoRejected != 0 || stats.DeletedDirs != 0 || stats.MissingDirs != 0 {
		t.Fatal("non idempotent sweep", stats)
	}
	tx.Rollback(ctx)
}
