package migrate

import (
	"strings"
	"testing"
)

// TestPostgres0049SCIMGroupMappingRoundTrip proves the new mapping table and
// member provenance column: up from 0048 preserves existing manual members,
// downgrade is refused while SCIM data exists, and up/down/up is clean.
func TestPostgres0049SCIMGroupMappingRoundTrip(t *testing.T) {
	ctx, c, schema := testDB(t)
	upgradeTo(t, ctx, c, schema, "20261224_0048")
	testExec(t, ctx, c, `INSERT INTO users(id,username,email,is_active,role) VALUES('00000000-0000-0000-0000-000000000001','u','u@example.test',true,'member');
INSERT INTO portfolios(id,name,key,status) VALUES('00000000-0000-0000-0000-000000000101','P','P0049','active');
INSERT INTO organizations(id,slug,name,isolation_mode) VALUES('00000000-0000-0000-0000-000000000201','org-0049','Org 0049','portfolio_logical');
INSERT INTO teams(id,name,key,status,portfolio_id) VALUES('00000000-0000-0000-0000-000000000301','Team','T0049','active','00000000-0000-0000-0000-000000000101');
INSERT INTO team_members(id,team_id,user_id,role) VALUES('00000000-0000-0000-0000-000000000401','00000000-0000-0000-0000-000000000301','00000000-0000-0000-0000-000000000001','member');`)
	upgradeTo(t, ctx, c, schema, "20261224_0049")
	heads, err := Run(ctx, c, schema, "status", "")
	if err != nil || strings.Join(heads, ",") != "20261224_0049" {
		t.Fatal(heads, err)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM team_members WHERE provisioned_by='manual' AND provisioned_group_id IS NULL", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM scim_group_mappings", 0)

	testExec(t, ctx, c, `INSERT INTO scim_group_mappings(id,organization_id,team_id,external_id,display_name,provisioned_by)
VALUES('00000000-0000-0000-0000-000000000501','00000000-0000-0000-0000-000000000201','00000000-0000-0000-0000-000000000301','ext-0049','Team','scim');
UPDATE team_members SET provisioned_by='scim', provisioned_group_id='00000000-0000-0000-0000-000000000501' WHERE id='00000000-0000-0000-0000-000000000401';`)
	if _, err := Run(ctx, c, schema, "down", "20261224_0048"); err == nil || !strings.Contains(err.Error(), "SCIM group mappings") {
		t.Fatalf("downgrade guard err=%v", err)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM alembic_version WHERE version_num='20261224_0049'", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM scim_group_mappings", 1)

	testExec(t, ctx, c, "DELETE FROM scim_group_mappings")
	if _, err := Run(ctx, c, schema, "down", "20261224_0048"); err == nil || !strings.Contains(err.Error(), "SCIM member provenance") {
		t.Fatalf("member guard err=%v", err)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM alembic_version WHERE version_num='20261224_0049'", 1)
	testExec(t, ctx, c, "UPDATE team_members SET provisioned_by='manual' WHERE id='00000000-0000-0000-0000-000000000401'")
	heads, err = Run(ctx, c, schema, "down", "20261224_0048")
	if err != nil || strings.Join(heads, ",") != "20261224_0048" {
		t.Fatal(heads, err)
	}
	var tableExists, columnExists bool
	if err := c.QueryRow(ctx, "SELECT to_regclass('scim_group_mappings') IS NOT NULL").Scan(&tableExists); err != nil || tableExists {
		t.Fatal("mapping table survived downgrade", tableExists, err)
	}
	if err := c.QueryRow(ctx, "SELECT EXISTS(SELECT 1 FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='team_members' AND column_name='provisioned_by')").Scan(&columnExists); err != nil || columnExists {
		t.Fatal("provenance column survived downgrade", columnExists, err)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM team_members", 1)
	upgradeTo(t, ctx, c, schema, "head")
	testInt(t, ctx, c, "SELECT count(*) FROM team_members WHERE provisioned_by='manual'", 1)
}
