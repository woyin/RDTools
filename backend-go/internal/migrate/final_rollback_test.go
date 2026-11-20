package migrate

import (
	"strings"
	"testing"
)

func TestPostgresFinalRollback(t *testing.T) {
	ctx, c, schema := testDB(t)
	upgradeTo(t, ctx, c, schema, "20260928_0015")
	testExec(t, ctx, c, `INSERT INTO users(id,username,email,is_active,role) VALUES('00000000-0000-0000-0000-000000000001','rollback','rollback',true,'admin');INSERT INTO projects(id,name,key,status,owner_id) SELECT id,'Rollback','R','active',id FROM users;
 INSERT INTO issues(id,project_id,issue_key,issue_type,summary,status,priority,reporter_id,source_key) SELECT '00000000-0000-0000-0000-000000000101',id,'OLD-1','bug','One','open','medium',id,'duplicate' FROM users;
 INSERT INTO issues(id,project_id,issue_key,issue_type,summary,status,priority,reporter_id,source_key) SELECT '00000000-0000-0000-0000-000000000102',id,'OLD-2','bug','Two','open','medium',id,'different' FROM users;`)
	upgradeTo(t, ctx, c, schema, "20260928_0016")
	// Existing issues enforce source_key uniqueness: remove only this fixture
	// constraint to simulate divergent historical data at the migration boundary.
	testExec(t, ctx, c, "ALTER TABLE issues DROP CONSTRAINT uq_issues_source_key;UPDATE issues SET source_key='duplicate'")
	if _, e := Run(ctx, c, schema, "up", "20260928_0017"); e == nil || !strings.Contains(e.Error(), "uq_work_items_source_key") {
		t.Fatal("expected uniqueness failure", e)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM issues", 2)
	testInt(t, ctx, c, "SELECT count(*) FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='work_items' AND column_name='source_key'", 0)
	testExec(t, ctx, c, "UPDATE issues SET source_key=issue_key")
	upgradeTo(t, ctx, c, schema, "20260928_0017")
	testExec(t, ctx, c, `INSERT INTO sprints(id,project_id,name,status) SELECT '00000000-0000-0000-0000-000000000201',id,'Sprint','active' FROM users;
 INSERT INTO sprint_items(id,sprint_id,item_type,title,status) VALUES('00000000-0000-0000-0000-000000000301','00000000-0000-0000-0000-000000000201','task','Orphan','todo');
 INSERT INTO work_item_key_aliases(id,key,work_item_id) SELECT '00000000-0000-0000-0000-000000000401','R-3',work_item_id FROM legacy_id_map WHERE legacy_id='00000000-0000-0000-0000-000000000101';`)
	if _, e := Run(ctx, c, schema, "up", "20260928_0018"); e == nil {
		t.Fatal("expected alias collision")
	}
	testInt(t, ctx, c, "SELECT count(*) FROM work_items WHERE source_summary='sprint_item_migration'", 0)
	testInt(t, ctx, c, "SELECT count(*) FROM sprint_items WHERE work_item_id IS NULL", 1)
	testInt(t, ctx, c, "SELECT next_work_item_number FROM projects", 3)
	testExec(t, ctx, c, "DELETE FROM work_item_key_aliases WHERE key='R-3'")
	upgradeTo(t, ctx, c, schema, "20260928_0018")
	if _, e := Run(ctx, c, schema, "down", "20260928_0017"); e != nil {
		t.Fatal(e)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM sprint_items WHERE title='Orphan' AND status='todo' AND item_type='task'", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM work_items WHERE source_summary='sprint_item_migration'", 1)
	if _, e := Run(ctx, c, schema, "down", "20260928_0015"); e != nil {
		t.Fatal("issue unmerge", e)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM work_items WHERE source_summary='issue_merge'", 0)
	testInt(t, ctx, c, "SELECT count(*) FROM legacy_id_map WHERE entity_type='issue'", 0)
}
func TestPostgresEventSequenceExistingColumns(t *testing.T) {
	ctx, c, schema := testDB(t)
	upgradeTo(t, ctx, c, schema, "20260928_0021")
	testExec(t, ctx, c, `INSERT INTO users(id,username,email,is_active,role) VALUES('00000000-0000-0000-0000-000000000001','events','events',true,'admin');INSERT INTO projects(id,name,key,status,owner_id) SELECT id,'Events','E','active',id FROM users;
 ALTER TABLE projects ADD COLUMN event_sequence BIGINT NOT NULL DEFAULT 0;ALTER TABLE activity_logs ADD COLUMN project_sequence BIGINT;
 INSERT INTO activity_logs(id,project_id,user_id,action,entity_type,entity_id,entity_title,created_at) SELECT '00000000-0000-0000-0000-000000000101',id,id,'updated','project',id,'Events','2026-02-01' FROM users;
 INSERT INTO activity_logs(id,project_id,user_id,action,entity_type,entity_id,entity_title,created_at) SELECT '00000000-0000-0000-0000-000000000102',id,id,'updated','project',id,'Events','2026-01-01' FROM users;`)
	upgradeTo(t, ctx, c, schema, "20260930_0022")
	testInt(t, ctx, c, "SELECT event_sequence::integer FROM projects", 2)
	testInt(t, ctx, c, "SELECT project_sequence::integer FROM activity_logs WHERE id='00000000-0000-0000-0000-000000000102'", 1)
}
func TestFinalConditionsRQL(t *testing.T) {
	for _, tc := range []struct{ raw, sort, want string }{
		{`[{"field":"title","operator":"contains","value":"a'b"}]`, "", `text ~ "a'b"`},
		{`[{"field":"title","operator":"contains","value":"a'b\"c"}]`, "", ""},
		{`[{"field":"status","operator":"in","value":["done","closed"]}]`, `{"field":"updated_at","direction":"asc"}`, `status IN ('done', 'closed') ORDER BY updated ASC`},
		{`[{"field":"priority","operator":"is_not_empty"}]`, "", `priority IS NOT EMPTY`},
		{`[{"field":"title","operator":"eq","value":"x"}]`, "", ""},
		{`[{"field":"status","operator":"eq","value":"done"},{"field":"tags","operator":"eq","value":"x"}]`, "", `status = 'done'`},
		{`not json`, "", ""},
		{`[{"field":"priority","operator":"eq","value":true}]`, "", `priority = '1'`},
		{`[{"field":"status","operator":"in","value":[["a","b"],{"z":true,"a":null}]}]`, "", `status IN ("['a', 'b']", "{'z': True, 'a': None}")`},
	} {
		got, _ := conditionsRQL(tc.raw, tc.sort, nil)
		if got != tc.want {
			t.Fatalf("%s got %q want %q", tc.raw, got, tc.want)
		}
	}
}
