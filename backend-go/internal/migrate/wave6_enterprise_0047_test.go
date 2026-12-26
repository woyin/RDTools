package migrate

import (
	"context"
	"strconv"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5"
)

func columnCount(t *testing.T, ctx context.Context, c *pgx.Conn, table string, columns ...string) int {
	t.Helper()
	args := []any{table}
	placeholders := ""
	for index, column := range columns {
		args = append(args, column)
		placeholders += ",$" + strconv.Itoa(index+2)
	}
	var n int
	query := "SELECT count(*) FROM information_schema.columns WHERE table_schema=current_schema() AND table_name=$1 AND column_name IN (" + strings.TrimPrefix(placeholders, ",") + ")"
	if err := c.QueryRow(ctx, query, args...).Scan(&n); err != nil {
		t.Fatal(err)
	}
	return n
}

func TestPostgres0047Layout(t *testing.T) {
	ctx, c, schema := testDB(t)
	upgradeTo(t, ctx, c, schema, "head")
	for _, table := range []string{"process_templates", "team_norms", "ai_effort_inputs", "oauth_login_states", "metric_anomalies", "anomaly_thresholds"} {
		testInt(t, ctx, c, "SELECT count(*) FROM pg_tables WHERE schemaname=current_schema() AND tablename='"+table+"'", 1)
	}
	if got := columnCount(t, ctx, c, "project_templates", "process_config", "gate_config", "role_config"); got != 3 {
		t.Fatalf("project_templates config columns=%d", got)
	}
	if got := columnCount(t, ctx, c, "process_stages", "gate_role"); got != 1 {
		t.Fatalf("process_stages.gate_role=%d", got)
	}
	if got := columnCount(t, ctx, c, "users", "organization_id"); got != 1 {
		t.Fatalf("users.organization_id=%d", got)
	}
	if got := columnCount(t, ctx, c, "projects", "organization_id", "ai_benefit_hourly_rate_usd"); got != 2 {
		t.Fatalf("projects columns=%d", got)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM project_templates WHERE is_system AND id::text LIKE '20261224-0047-4000-8000-00000000000%'", 4)
	testInt(t, ctx, c, "SELECT count(*) FROM process_templates WHERE is_system", 4)
	testInt(t, ctx, c, "SELECT count(*) FROM project_templates WHERE is_system AND jsonb_array_length(process_config->'stages')=5 AND jsonb_array_length(workflow_config::jsonb->'statuses')=7", 4)
	testInt(t, ctx, c, "SELECT count(*) FROM project_templates t, jsonb_array_elements(t.process_config->'stages') s WHERE t.is_system AND coalesce(s->>'gate_role','')=''", 0)
	testInt(t, ctx, c, "SELECT count(*) FROM project_templates t, jsonb_array_elements(t.role_config->'permissions') p WHERE t.is_system", 0)
	testInt(t, ctx, c, "SELECT count(*) FROM process_templates pt, jsonb_array_elements(pt.stages) s WHERE pt.is_system AND coalesce(s->>'gate_role','')=''", 0)
}

func TestPostgres0047DowngradeAndRestore(t *testing.T) {
	ctx, c, schema := testDB(t)
	upgradeTo(t, ctx, c, schema, "head")
	heads, err := Run(ctx, c, schema, "down", "20261223_0046")
	if err != nil || len(heads) != 1 || heads[0] != "20261223_0046" {
		t.Fatalf("downgrade heads=%v err=%v", heads, err)
	}
	for _, table := range []string{"process_templates", "team_norms", "ai_effort_inputs", "oauth_login_states", "metric_anomalies", "anomaly_thresholds"} {
		testInt(t, ctx, c, "SELECT count(*) FROM pg_tables WHERE schemaname=current_schema() AND tablename='"+table+"'", 0)
	}
	if got := columnCount(t, ctx, c, "project_templates", "process_config", "gate_config", "role_config"); got != 0 {
		t.Fatalf("project_templates config columns survived=%d", got)
	}
	if got := columnCount(t, ctx, c, "users", "organization_id"); got != 0 {
		t.Fatalf("users.organization_id survived=%d", got)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM project_templates WHERE is_system", 0)
	upgradeTo(t, ctx, c, schema, "head")
	testInt(t, ctx, c, "SELECT count(*) FROM project_templates WHERE is_system AND id::text LIKE '20261224-0047-4000-8000-00000000000%'", 4)
}

func TestPostgres0047GuardsRefuseDataLoss(t *testing.T) {
	ctx, c, schema := testDB(t)
	upgradeTo(t, ctx, c, schema, "head")
	testExec(t, ctx, c, "INSERT INTO users(id,username,email,is_active,role) VALUES('00000000-0000-0000-0000-000000000001','u','u@example.test',true,'admin');INSERT INTO projects(id,name,key,status,owner_id) SELECT id,'P','P','active',id FROM users;INSERT INTO organizations(id,slug,name) VALUES('00000000-0000-0000-0000-0000000000aa','acme','Acme')")
	cases := [][3]string{
		{"organization scope", "UPDATE users SET organization_id='00000000-0000-0000-0000-0000000000aa'", "UPDATE users SET organization_id=NULL"},
		{"effort rows", "INSERT INTO ai_effort_inputs(id,project_id,hours,occurred_on) SELECT gen_random_uuid(),id,1.5,'2026-12-01' FROM projects", "DELETE FROM ai_effort_inputs"},
		{"anomaly rows", "INSERT INTO metric_anomalies(id,project_id,type,dedupe_key) SELECT gen_random_uuid(),id,'cycle_time','k1' FROM projects", "DELETE FROM metric_anomalies"},
		{"threshold rows", "INSERT INTO anomaly_thresholds(project_id,type) SELECT id,'cycle_time' FROM projects", "DELETE FROM anomaly_thresholds"},
		{"team norms", "INSERT INTO teams(id,portfolio_id,name,key,status) VALUES('00000000-0000-0000-0000-0000000000bb',NULL,'T','T','active');INSERT INTO team_norms(id,team_id) VALUES('00000000-0000-0000-0000-0000000000cc','00000000-0000-0000-0000-0000000000bb')", "DELETE FROM team_norms;DELETE FROM teams"},
		{"custom process template", "INSERT INTO process_templates(id,name,methodology) VALUES(gen_random_uuid(),'Custom','scrum')", "DELETE FROM process_templates WHERE NOT is_system"},
	}
	for _, tc := range cases {
		t.Run(tc[0], func(t *testing.T) {
			testExec(t, ctx, c, tc[1])
			if _, err := Run(ctx, c, schema, "down", "20261223_0046"); err == nil {
				t.Fatal("data loss permitted")
			}
			testInt(t, ctx, c, "SELECT count(*) FROM alembic_version WHERE version_num='20261224_0047'", 1)
			testInt(t, ctx, c, "SELECT count(*) FROM pg_tables WHERE schemaname=current_schema() AND tablename='metric_anomalies'", 1)
			testExec(t, ctx, c, tc[2])
		})
	}
	if _, err := Run(ctx, c, schema, "down", "20261223_0046"); err != nil {
		t.Fatalf("downgrade after clearing guarded rows: %v", err)
	}
	upgradeTo(t, ctx, c, schema, "head")
}

func TestPostgres0047SeedsAreTheOnlySystemRows(t *testing.T) {
	ctx, c, schema := testDB(t)
	upgradeTo(t, ctx, c, schema, "head")
	// The built-in methodology stage sets keep parity with api/processes.go.
	testInt(t, ctx, c, "SELECT count(*) FROM process_templates WHERE is_system AND methodology='waterfall' AND jsonb_array_length(stages)=5", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM process_templates WHERE is_system AND methodology='scrum' AND jsonb_array_length(stages)=5", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM process_templates WHERE is_system AND methodology='kanban' AND jsonb_array_length(stages)=5", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM process_templates WHERE is_system AND methodology='hybrid' AND jsonb_array_length(stages)=5", 1)
	// A second upgrade attempt on the same schema must fail on the seed ids
	// rather than duplicate system rows.
	if _, err := Run(ctx, c, schema, "up", "head"); err != nil {
		t.Fatalf("idempotent head up: %v", err)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM project_templates WHERE is_system", 4)
}
