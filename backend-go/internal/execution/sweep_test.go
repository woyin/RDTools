package execution

import (
	"context"
	"github.com/woyin/RDTools/backend-go/internal/scheduler"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestPostgresWorkerWorkspaceSweep(t *testing.T) {
	p := database(t)
	ctx := context.Background()
	w := worker(p)
	root := t.TempDir()
	run := "00000000-0000-0000-0000-000000000011"
	path := filepath.Join(root, "run-"+run)
	if e := os.Mkdir(path, 0700); e != nil {
		t.Fatal(e)
	}
	exec(t, p, `INSERT INTO agent_runs(id,project_id,user_id,goal,status,step_count,attempt,workspace_path,created_at,finished_at) VALUES($1::uuid,$2::uuid,$2::uuid,'sweep','completed',0,1,$3,now()-interval '2 days',now()-interval '2 days')`, run, project, path)
	w.Options.Maintenance.WorkspaceRoot = root
	w.Options.Maintenance.ApprovalWindow = 24 * time.Hour
	w.Options.Maintenance.TerminalWindow = time.Hour
	enqueue(t, p, project, scheduler.WorkspaceSweep, scheduler.SweepWindow(time.Now()))
	if n, e := w.PollOnce(ctx); e != nil || n != 1 {
		t.Fatal(n, e)
	}
	if _, e := os.Stat(path); !os.IsNotExist(e) {
		t.Fatal("workspace not deleted", e)
	}
	count(t, p, "SELECT count(*) FROM execution_jobs WHERE status='succeeded'", 1)
	count(t, p, "SELECT count(*) FROM execution_attempts WHERE status='succeeded' AND finished_at IS NOT NULL", 1)
	count(t, p, "SELECT count(*) FROM audit_logs WHERE action='workspace_delete_done'", 1)
	count(t, p, "SELECT count(*) FROM audit_logs WHERE action='workspace_delete_pending'", 0)
}
