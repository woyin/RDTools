package migrate

import (
	"context"
	"strings"
	"testing"
)

func TestVerifiedReferences(t *testing.T) {
	p := "00000000-0000-0000-0000-000000000001"
	r := "00000000-0000-0000-0000-000000000002"
	for _, tc := range []struct {
		name, action string
		payload      map[string]any
		ok           bool
	}{
		{"run", "agent_run", map[string]any{"run_id": r}, true}, {"same", "agent_run", map[string]any{"run_id": r, "agent_run_id": strings.ReplaceAll(r, "-", "")}, true}, {"coding", "coding_run", map[string]any{"coding_run_id": r}, true}, {"contradiction", "agent_run", map[string]any{"run_id": r, "agent_run_id": p}, false}, {"opposite", "agent_run", map[string]any{"run_id": r, "coding_run_id": p}, false}, {"project", "agent_run", map[string]any{"run_id": r, "project_id": r}, false}, {"bad uuid", "agent_run", map[string]any{"run_id": "invalid"}, false}, {"numeric", "agent_run", map[string]any{"run_id": 12}, false}, {"empty", "agent_run", nil, false}, {"wrong action", "scheduled_task", map[string]any{"run_id": r}, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			_, _, ok := verifiedReference(tc.action, p, tc.payload)
			if ok != tc.ok {
				t.Fatal(ok)
			}
		})
	}
}
func TestPostgresLineageBackfill(t *testing.T) {
	ctx, c, schema := testDB(t)
	if _, e := Run(ctx, c, schema, "up", "e19a42cf730b"); e != nil {
		t.Fatal(e)
	}
	_, e := c.Exec(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES('00000000-0000-0000-0000-000000000001','test','test',true,'admin');INSERT INTO projects(id,name,key,status,owner_id) SELECT id,'test','T','active',id FROM users;
 INSERT INTO agent_runs(id,project_id,user_id,goal) SELECT id,id,id,'test' FROM users;
 INSERT INTO execution_jobs(id,project_id,action,payload,status,cancel_requested,attempt_count) SELECT id,id,'agent_run',json_build_object('run_id',id),'queued',false,0 FROM users;
 INSERT INTO execution_jobs(id,project_id,action,payload,status,cancel_requested,attempt_count) SELECT '00000000-0000-0000-0000-000000000002',id,'agent_run',json_build_object('run_id',id,'agent_run_id','00000000-0000-0000-0000-000000000003'),'queued',false,0 FROM users;`)
	if e != nil {
		t.Fatal(e)
	}
	if _, e = Run(ctx, c, schema, "up", "f21b84de906c"); e != nil {
		t.Fatal(e)
	}
	var bound, unresolved int
	if e = c.QueryRow(ctx, "SELECT count(*) FILTER(WHERE lineage_status='bound'),count(*) FILTER(WHERE lineage_status='legacy_unresolved') FROM execution_jobs").Scan(&bound, &unresolved); e != nil || bound != 1 || unresolved != 1 {
		t.Fatal(bound, unresolved, e)
	}
	if _, e = Run(ctx, c, schema, "down", "e19a42cf730b"); e == nil || !strings.Contains(e.Error(), "cannot discard persisted execution lineage") {
		t.Fatal(e)
	}
	if _, e = Run(ctx, c, schema, "up", "c3187ad460e2"); e != nil {
		t.Fatal(e)
	}
	var mode string
	if e = c.QueryRow(ctx, "SELECT execution_mode FROM agent_runs").Scan(&mode); e != nil || mode != "durable" {
		t.Fatal(mode, e)
	}
	if _, e = Run(ctx, c, schema, "down", "f21b84de906c"); e == nil {
		t.Fatal("durable mode lost")
	}
}
func TestPostgresDurableGuards(t *testing.T) {
	for _, tc := range []struct{ id, ddl string }{
		{"d47a61be209f", `CREATE TABLE agent_run_steps(operation_id uuid);INSERT INTO agent_run_steps VALUES ('00000000-0000-0000-0000-000000000001')`},
		{"e8d6179f2a43", `CREATE TABLE agent_run_steps(effect_attempt_id uuid);INSERT INTO agent_run_steps VALUES ('00000000-0000-0000-0000-000000000001')`},
		{"f2a3b4c5d6e7", `CREATE TABLE execution_attempts(workspace_path text);INSERT INTO execution_attempts VALUES ('workspace')`},
		{"82912096c108", `CREATE TABLE work_item_spec_operations(id integer);INSERT INTO work_item_spec_operations VALUES (1)`},
		{"ad6d0209c56b", `CREATE TABLE ai_draft_adoptions(id integer);INSERT INTO ai_draft_adoptions VALUES (1)`},
		{"20260928_0002", `CREATE TABLE execution_jobs(lineage_status text);INSERT INTO execution_jobs VALUES ('system')`},
		{"20260928_0008", `CREATE TABLE ai_usage_records(project_id uuid,prompt_tokens int,completion_tokens int,cached_tokens int,total_tokens int,outcome_status text,provider_request_id text,provider_details text,allocation_status text);INSERT INTO ai_usage_records DEFAULT VALUES`},
	} {
		t.Run(tc.id, func(t *testing.T) {
			ctx, c, schema := testDB(t)
			if _, e := c.Exec(ctx, tc.ddl); e != nil {
				t.Fatal(e)
			}
			g, e := History()
			if e != nil {
				t.Fatal(e)
			}
			if _, e = c.Exec(ctx, "CREATE TABLE alembic_version(version_num varchar(32) PRIMARY KEY)"); e != nil {
				t.Fatal(e)
			}
			if _, e = c.Exec(ctx, "INSERT INTO alembic_version VALUES ($1)", tc.id); e != nil {
				t.Fatal(e)
			}
			_, e = Run(ctx, c, schema, "down", g.Revisions[tc.id].Parents[0])
			if e == nil || !strings.Contains(e.Error(), "cannot ") {
				t.Fatal("guard did not run before DDL", e)
			}
			var version string
			if e = c.QueryRow(context.Background(), "SELECT version_num FROM alembic_version").Scan(&version); e != nil || version != tc.id {
				t.Fatal(version, e)
			}
		})
	}
}
