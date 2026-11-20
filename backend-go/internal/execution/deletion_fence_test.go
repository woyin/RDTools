package execution

import (
	"context"
	"github.com/woyin/RDTools/backend-go/internal/scheduler"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestPostgresCommittedDeletionLeaseFence(t *testing.T) {
	p := database(t)
	ctx := context.Background()
	root := t.TempDir()
	run := "00000000-0000-0000-0000-000000000011"
	path := filepath.Join(root, "run-"+run)
	if e := os.Mkdir(path, 0700); e != nil {
		t.Fatal(e)
	}
	exec(t, p, `INSERT INTO agent_runs(id,project_id,user_id,goal,status,step_count,attempt,workspace_path,created_at,finished_at) VALUES($1::uuid,$2::uuid,$2::uuid,'fence','completed',0,1,$3,now()-interval '2 days',now()-interval '2 days')`, run, project, path)
	enqueue(t, p, project, scheduler.WorkspaceSweep, scheduler.SweepWindow(time.Now()))
	j, e := Claim(ctx, p, "deleter", time.Minute, 1)
	if e != nil || j == nil {
		t.Fatal(j, e)
	}
	tx, e := trackedBegin(t, p, ctx)
	if e != nil {
		t.Fatal(e)
	}
	s := &store.Store{}
	o := store.MaintenanceOptions{WorkspaceRoot: root, ApprovalWindow: 24 * time.Hour, TerminalWindow: time.Hour}
	if _, e = s.SweepWorkspacesTx(ctx, tx, project, o); e != nil {
		t.Fatal(e)
	}
	if e = tx.Commit(ctx); e != nil {
		t.Fatal(e)
	}
	exec(t, p, "UPDATE execution_jobs SET lease_expires_at=clock_timestamp()-interval '1 second'")
	l := store.ScheduledLease{JobID: j.ID, Token: j.Lease.Token, Owner: j.Lease.Owner}
	if _, e = s.DrainWorkspaceDeletionsForLease(ctx, p, l, project, root, 10); e == nil {
		t.Fatal("expired lease deleted workspace")
	}
	if _, e = os.Stat(path); e != nil {
		t.Fatal("expired lease deleted", e)
	}
	count(t, p, "SELECT count(*) FROM audit_logs WHERE action='workspace_delete_pending'", 1)
	exec(t, p, "UPDATE execution_jobs SET lease_expires_at=clock_timestamp()+interval '1 minute'")
	d, e := s.DrainWorkspaceDeletionsForLease(ctx, p, l, project, root, 10)
	if e != nil || d.DeletedDirs != 1 {
		t.Fatal(d, e)
	}
	count(t, p, "SELECT count(*) FROM audit_logs WHERE action='workspace_delete_done'", 1)
}
