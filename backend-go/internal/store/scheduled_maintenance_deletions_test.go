package store

import (
	"context"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func maintenancePool(t *testing.T, ctx context.Context, c *pgx.Conn) *pgxpool.Pool {
	t.Helper()
	var schema string
	if e := c.QueryRow(ctx, "SELECT current_schema()").Scan(&schema); e != nil {
		t.Fatal(e)
	}
	cfg, e := pgxpool.ParseConfig(c.Config().ConnString())
	if e != nil {
		t.Fatal(e)
	}
	cfg.ConnConfig.RuntimeParams["search_path"] = schema
	p, e := pgxpool.NewWithConfig(ctx, cfg)
	if e != nil {
		t.Fatal(e)
	}
	t.Cleanup(p.Close)
	return p
}
func TestPostgresDeletionCommitRecovery(t *testing.T) {
	ctx, c := maintenanceDB(t)
	pool := maintenancePool(t, ctx, c)
	s := &Store{}
	root := t.TempDir()
	run := "00000000-0000-0000-0000-000000000011"
	path := filepath.Join(root, "run-"+run)
	if e := os.Mkdir(path, 0700); e != nil {
		t.Fatal(e)
	}
	now := time.Now().UTC()
	o := MaintenanceOptions{Now: now, WorkspaceRoot: root, ApprovalWindow: 24 * time.Hour, TerminalWindow: time.Hour}
	maintenanceExec(t, ctx, c, `INSERT INTO agent_runs(id,project_id,user_id,goal,status,step_count,attempt,workspace_path,created_at,finished_at) VALUES($1::uuid,$2::uuid,$2::uuid,'recover','completed',0,1,$3,$4,$4)`, run, maintenanceProject, path, now.Add(-48*time.Hour))
	tx, e := c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	if stats, e := s.SweepWorkspacesTx(ctx, tx, maintenanceProject, o); e != nil || stats.PendingDirs != 1 {
		t.Fatal(stats, e)
	}
	if d, e := s.DrainWorkspaceDeletions(ctx, pool, maintenanceProject, root, 10); e != nil || d.DeletedDirs != 0 {
		t.Fatal("uncommitted intent visible", d, e)
	}
	tx.Rollback(ctx)
	if _, e = os.Stat(path); e != nil {
		t.Fatal("rollback deleted directory", e)
	}
	maintenanceCount(t, ctx, c, "SELECT count(*) FROM audit_logs WHERE action='workspace_delete_pending'", 0)
	tx, e = c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	if _, e = s.SweepWorkspacesTx(ctx, tx, maintenanceProject, o); e != nil {
		t.Fatal(e)
	}
	if e = tx.Commit(ctx); e != nil {
		t.Fatal(e)
	}
	if _, e = os.Stat(path); e != nil {
		t.Fatal("staging deleted directory", e)
	}
	maintenanceExec(t, ctx, c, `CREATE FUNCTION reject_delete_commit() RETURNS trigger LANGUAGE plpgsql AS $$BEGIN IF NEW.action='workspace_delete_done' THEN RAISE EXCEPTION 'test final commit failure'; END IF; RETURN NEW; END$$;CREATE CONSTRAINT TRIGGER reject_delete_commit AFTER UPDATE ON audit_logs DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reject_delete_commit();`)
	if _, e = s.DrainWorkspaceDeletions(ctx, pool, maintenanceProject, root, 10); e == nil {
		t.Fatal("expected commit refusal")
	}
	if _, e = os.Stat(path); !os.IsNotExist(e) {
		t.Fatal("delete did not run", e)
	}
	maintenanceCount(t, ctx, c, "SELECT count(*) FROM audit_logs WHERE action='workspace_delete_pending'", 1)
	maintenanceCount(t, ctx, c, "SELECT count(*) FROM agent_runs WHERE workspace_path IS NOT NULL", 1)
	maintenanceExec(t, ctx, c, "DROP TRIGGER reject_delete_commit ON audit_logs")
	d, e := s.DrainWorkspaceDeletions(ctx, pool, maintenanceProject, root, 10)
	if e != nil || d.MissingDirs != 1 {
		t.Fatal(d, e)
	}
	maintenanceCount(t, ctx, c, "SELECT count(*) FROM audit_logs WHERE action='workspace_delete_pending'", 0)
	maintenanceCount(t, ctx, c, "SELECT count(*) FROM audit_logs WHERE action='workspace_delete_done'", 1)
	maintenanceCount(t, ctx, c, "SELECT count(*) FROM agent_runs WHERE workspace_path IS NOT NULL", 0)
}
