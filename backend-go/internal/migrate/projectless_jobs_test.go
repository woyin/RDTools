package migrate

import (
	"strings"
	"testing"
)

func TestPostgresProjectlessJobs0041(t *testing.T) {
	ctx, conn, schema := testDB(t)
	upgradeTo(t, ctx, conn, schema, "head")
	testExec(t, ctx, conn, `INSERT INTO execution_jobs(id,action,lineage_status,payload,status,cancel_requested,attempt_count)
 VALUES(gen_random_uuid(),'scheduled_task','system','{}','pending',false,0)`)
	if _, err := Run(ctx, conn, schema, "down", "20261117_0040"); err == nil || !strings.Contains(err.Error(), "projectless jobs exist") {
		t.Fatalf("expected guarded downgrade, got %v", err)
	}
	testInt(t, ctx, conn, "SELECT count(*) FROM execution_jobs WHERE project_id IS NULL", 1)
	testInt(t, ctx, conn, "SELECT count(*) FROM alembic_version WHERE version_num='20261120_0041'", 1)
	testExec(t, ctx, conn, "DELETE FROM execution_jobs WHERE project_id IS NULL")
	heads, err := Run(ctx, conn, schema, "down", "20261117_0040")
	if err != nil || len(heads) != 1 || heads[0] != "20261117_0040" {
		t.Fatalf("downgrade heads=%v err=%v", heads, err)
	}
	testInt(t, ctx, conn, "SELECT count(*) FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='execution_jobs' AND column_name='project_id' AND is_nullable='NO'", 1)
}
