package migrate

import (
	"strings"
	"testing"
)

// TestPostgres0051OnboardingStarterRoundTrip proves migration 0051 creates the
// per-account onboarding state and starter-template application tables, hides
// pre-existing accounts by default, guards rollback while applications exist,
// and round-trips up/down/up cleanly.
func TestPostgres0051OnboardingStarterRoundTrip(t *testing.T) {
	ctx, c, schema := testDB(t)
	upgradeTo(t, ctx, c, schema, "20261225_0050")
	testExec(t, ctx, c, `INSERT INTO users(id,username,email,is_active,role) VALUES('00000000-0000-0000-0000-000000005101','legacy-0051','legacy-0051@example.test',true,'member')`)
	upgradeTo(t, ctx, c, schema, "20261226_0051")
	testInt(t, ctx, c, "SELECT count(*) FROM alembic_version WHERE version_num='20261226_0051'", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM user_onboarding_state WHERE user_id='00000000-0000-0000-0000-000000005101' AND visible=false", 1)
	testExec(t, ctx, c, `INSERT INTO users(id,username,email,is_active,role) VALUES('00000000-0000-0000-0000-000000005102','new-0051','new-0051@example.test',true,'member')`)
	testInt(t, ctx, c, "SELECT count(*) FROM user_onboarding_state WHERE user_id='00000000-0000-0000-0000-000000005102'", 0)

	testExec(t, ctx, c, `INSERT INTO projects(id,name,key,status,owner_id) VALUES('00000000-0000-0000-0000-000000005201','P0051','P51','active','00000000-0000-0000-0000-000000005101')`)
	testExec(t, ctx, c, `INSERT INTO project_templates(id,name,description,template_type,icon,custom_fields_config,is_system,is_active) VALUES('00000000-0000-0000-0000-000000005301','T0051','','simple',NULL,'{"fields":[]}',false,true)`)
	testExec(t, ctx, c, `INSERT INTO project_template_applications(project_id,template_id,applied_by,applied_at) VALUES('00000000-0000-0000-0000-000000005201','00000000-0000-0000-0000-000000005301','00000000-0000-0000-0000-000000005101',now())`)
	if _, err := Run(ctx, c, schema, "down", "20261225_0050"); err == nil || !strings.Contains(err.Error(), "cannot drop starter template applications") {
		t.Fatalf("rollback guard err=%v", err)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM alembic_version WHERE version_num='20261226_0051'", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM project_template_applications", 1)

	testExec(t, ctx, c, `DELETE FROM project_template_applications`)
	if _, err := Run(ctx, c, schema, "down", "20261225_0050"); err != nil {
		t.Fatal(err)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM pg_tables WHERE schemaname=current_schema() AND tablename IN('user_onboarding_state','project_template_applications')", 0)
	testInt(t, ctx, c, "SELECT count(*) FROM alembic_version WHERE version_num='20261225_0050'", 1)
	upgradeTo(t, ctx, c, schema, "head")
	testInt(t, ctx, c, "SELECT count(*) FROM user_onboarding_state WHERE user_id='00000000-0000-0000-0000-000000005101' AND visible=false", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM user_onboarding_state WHERE user_id='00000000-0000-0000-0000-000000005102' AND visible=false", 1)
}
