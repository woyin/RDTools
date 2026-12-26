package migrate

import (
	"strings"
	"testing"
)

// TestPostgres0050SCIMExternalSeparationRoundTrip proves migration 0050 keeps
// trusted OAuth login bindings in users.external_id, moves only provable SCIM
// externalIds into users.scim_external_id, refuses to auto-bind ambiguous or
// duplicated values, enforces uniqueness, and rolls back safely.
func TestPostgres0050SCIMExternalSeparationRoundTrip(t *testing.T) {
	ctx, c, schema := testDB(t)
	upgradeTo(t, ctx, c, schema, "20261224_0049")
	testExec(t, ctx, c, `
INSERT INTO users(id,username,email,is_active,role,external_id) VALUES
 ('00000000-0000-0000-0000-000000000001','u1','u1@example.test',true,'member','ext-scim-1'),
 ('00000000-0000-0000-0000-000000000002','u2','u2@example.test',true,'member','oidc:https://idp.example|sub-1'),
 ('00000000-0000-0000-0000-000000000003','u3','u3@example.test',true,'member','oidc:https://idp.example|sub-2'),
 ('00000000-0000-0000-0000-000000000004','u4','u4@example.test',true,'member','github:12345'),
 ('00000000-0000-0000-0000-000000000005','u5','u5@example.test',true,'member','dup-ext'),
 ('00000000-0000-0000-0000-000000000007','u7','u7@example.test',true,'member','mystery'),
 ('00000000-0000-0000-0000-000000000008','u8','u8@example.test',true,'member','ext-sync-3');
INSERT INTO audit_logs(id,action,entity_type,entity_id,changes) VALUES
 ('00000000-0000-0000-0000-000000001001','scim.user.provision','user','00000000-0000-0000-0000-000000000001','{"external_id":"ext-scim-1"}'),
 ('00000000-0000-0000-0000-000000001002','scim.user.provision','user','00000000-0000-0000-0000-000000000003','{"external_id":"ext-scim-2"}'),
 ('00000000-0000-0000-0000-000000001003','scim.user.provision','user','00000000-0000-0000-0000-000000000004','{"external_id":"github:12345"}'),
 ('00000000-0000-0000-0000-000000001004','scim.user.provision','user','00000000-0000-0000-0000-000000000005','{"external_id":"shared-ev"}'),
 ('00000000-0000-0000-0000-000000001005','scim.user.provision','user','00000000-0000-0000-0000-000000000007','{"external_id":"shared-ev"}');
INSERT INTO scim_sync_logs(id,external_id,username,operation,status,detail) VALUES
 ('00000000-0000-0000-0000-000000002001','ext-scim-1','u1','upsert','succeeded','seed'),
 ('00000000-0000-0000-0000-000000002002','ext-sync-3','u8','upsert','succeeded','seed');
`)
	upgradeTo(t, ctx, c, schema, "20261225_0050")

	type row struct{ external, scim *string }
	load := func(id string) row {
		t.Helper()
		var r row
		if err := c.QueryRow(ctx, `SELECT external_id, scim_external_id FROM users WHERE id=$1::uuid`, id).Scan(&r.external, &r.scim); err != nil {
			t.Fatal(err)
		}
		return r
	}
	expect := func(id, wantExternal, wantSCIM string) {
		t.Helper()
		r := load(id)
		gotExternal, gotSCIM := "", ""
		if r.external != nil {
			gotExternal = *r.external
		}
		if r.scim != nil {
			gotSCIM = *r.scim
		}
		if gotExternal != wantExternal || gotSCIM != wantSCIM {
			t.Fatalf("user %s external=%q scim=%q, want external=%q scim=%q", id, gotExternal, gotSCIM, wantExternal, wantSCIM)
		}
	}
	// Provable SCIM ids move out of the login column.
	expect("00000000-0000-0000-0000-000000000001", "", "ext-scim-1")
	expect("00000000-0000-0000-0000-000000000008", "", "ext-sync-3")
	// Trusted OAuth bindings are preserved; the SCIM id is recovered beside them.
	expect("00000000-0000-0000-0000-000000000002", "oidc:https://idp.example|sub-1", "")
	expect("00000000-0000-0000-0000-000000000003", "oidc:https://idp.example|sub-2", "ext-scim-2")
	// Ambiguous (OAuth-shaped), duplicated and unproven values are never auto-bound.
	expect("00000000-0000-0000-0000-000000000004", "github:12345", "")
	expect("00000000-0000-0000-0000-000000000005", "dup-ext", "")
	expect("00000000-0000-0000-0000-000000000007", "mystery", "")

	// The SCIM identifier is unique when present.
	if _, err := c.Exec(ctx, `UPDATE users SET scim_external_id='ext-scim-1' WHERE id='00000000-0000-0000-0000-000000000007'`); err == nil || !strings.Contains(err.Error(), "23505") {
		t.Fatalf("duplicate scim_external_id accepted: %v", err)
	}

	// Downgrade is refused while an account holds both a login binding and a SCIM id.
	if _, err := Run(ctx, c, schema, "down", "20261224_0049"); err == nil || !strings.Contains(err.Error(), "login binding and a SCIM externalId") {
		t.Fatalf("coexistence downgrade guard err=%v", err)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM alembic_version WHERE version_num='20261225_0050'", 1)
	var columnExists bool
	if err := c.QueryRow(ctx, "SELECT EXISTS(SELECT 1 FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='users' AND column_name='scim_external_id')").Scan(&columnExists); err != nil || !columnExists {
		t.Fatalf("column dropped despite guard: %v %v", columnExists, err)
	}
	// Drop the coexistence so the collision guard is exercised next.
	testExec(t, ctx, c, `UPDATE users SET external_id=NULL WHERE id='00000000-0000-0000-0000-000000000003'`)
	testExec(t, ctx, c, `UPDATE users SET external_id='ext-scim-1' WHERE id='00000000-0000-0000-0000-000000000002'`)
	if _, err := Run(ctx, c, schema, "down", "20261224_0049"); err == nil || !strings.Contains(err.Error(), "collides with another login binding") {
		t.Fatalf("collision downgrade guard err=%v", err)
	}
	testExec(t, ctx, c, `UPDATE users SET external_id='oidc:https://idp.example|sub-1' WHERE id='00000000-0000-0000-0000-000000000002'`)

	heads, err := Run(ctx, c, schema, "down", "20261224_0049")
	if err != nil || strings.Join(heads, ",") != "20261224_0049" {
		t.Fatalf("down to 0049 heads=%v err=%v", heads, err)
	}
	if err := c.QueryRow(ctx, "SELECT EXISTS(SELECT 1 FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='users' AND column_name='scim_external_id')").Scan(&columnExists); err != nil || columnExists {
		t.Fatalf("column survived downgrade: %v %v", columnExists, err)
	}
	// Every SCIM identifier is restored into the legacy column.
	testInt(t, ctx, c, "SELECT count(*) FROM users WHERE id='00000000-0000-0000-0000-000000000001' AND external_id='ext-scim-1'", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM users WHERE id='00000000-0000-0000-0000-000000000008' AND external_id='ext-sync-3'", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM users WHERE id='00000000-0000-0000-0000-000000000003' AND external_id='ext-scim-2'", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM users WHERE id='00000000-0000-0000-0000-000000000002' AND external_id='oidc:https://idp.example|sub-1'", 1)

	// Up/down/up is clean and idempotent.
	upgradeTo(t, ctx, c, schema, "20261225_0050")
	expect("00000000-0000-0000-0000-000000000001", "", "ext-scim-1")
	expect("00000000-0000-0000-0000-000000000003", "", "ext-scim-2")
	expect("00000000-0000-0000-0000-000000000002", "oidc:https://idp.example|sub-1", "")
}
