package migrate

import (
	"context"
	"fmt"
	"github.com/jackc/pgx/v5"
	"strings"
	"testing"
)

func testExec(t *testing.T, ctx context.Context, c *pgx.Conn, sql string, args ...any) {
	t.Helper()
	if _, e := c.Exec(ctx, sql, args...); e != nil {
		t.Fatal(e)
	}
}
func testInt(t *testing.T, ctx context.Context, c *pgx.Conn, query string, want int) {
	t.Helper()
	var n int
	if e := c.QueryRow(ctx, query).Scan(&n); e != nil || n != want {
		t.Fatalf("%s: got %d want %d: %v", query, n, want, e)
	}
}
func upgradeTo(t *testing.T, ctx context.Context, c *pgx.Conn, schema, target string) {
	t.Helper()
	if _, e := Run(ctx, c, schema, "up", target); e != nil {
		t.Fatal(e)
	}
}
func TestPostgresEmptyHead(t *testing.T) {
	ctx, c, schema := testDB(t)
	upgradeTo(t, ctx, c, schema, "head")
	heads, e := Run(ctx, c, schema, "status", "")
	if e != nil || strings.Join(heads, ",") != "20261226_0051" {
		t.Fatal(heads, e)
	}
	if _, e = Run(ctx, c, schema, "down", "20260729_0020"); e != nil {
		t.Fatal(e)
	}
	upgradeTo(t, ctx, c, schema, "head")
	if _, e = Run(ctx, c, schema, "down", "base"); e != nil {
		t.Fatal("full historical downgrade", e)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM pg_tables WHERE schemaname=current_schema() AND tablename<>'alembic_version'", 0)
	upgradeTo(t, ctx, c, schema, "head")
}
func TestPostgresHistoricalDataToHead(t *testing.T) {
	ctx, c, schema := testDB(t)
	upgradeTo(t, ctx, c, schema, "20260928_0013")
	testExec(t, ctx, c, `INSERT INTO users(id,username,email,is_active,role) VALUES('00000000-0000-0000-0000-000000000001','history','history',true,'admin');INSERT INTO projects(id,name,key,status,owner_id) SELECT id,'History','H','active',id FROM users;
 INSERT INTO work_items(id,project_id,title,type,status,priority,clarification_questions,description,number,rank) SELECT '00000000-0000-0000-0000-000000000010',id,'linked','task','needs_triage','high','[]','existing description',1,'000000' FROM users;UPDATE projects SET next_work_item_number=2;
 INSERT INTO requirements(id,project_id,parent_id,work_item_id,title,description,type,priority,status,reporter_id,notes,sort_order) SELECT '00000000-0000-0000-0000-000000000101',id,NULL,NULL,'Epic','epic description','business','high','approved',id,NULL,1 FROM users;
 INSERT INTO requirements(id,project_id,parent_id,work_item_id,title,description,type,priority,status,reporter_id,notes,sort_order) SELECT '00000000-0000-0000-0000-000000000102',id,'00000000-0000-0000-0000-000000000101',NULL,'Story','story description','functional','medium','verified',id,'notes',2 FROM users;
 INSERT INTO requirements(id,project_id,parent_id,work_item_id,title,description,type,priority,status,reporter_id,notes,sort_order) SELECT '00000000-0000-0000-0000-000000000103',id,'00000000-0000-0000-0000-000000000102',NULL,'Child',NULL,'non_functional','medium','rejected',id,NULL,3 FROM users;
 INSERT INTO requirements(id,project_id,work_item_id,title,description,type,priority,status,reporter_id,notes,sort_order) SELECT '00000000-0000-0000-0000-000000000104',id,'00000000-0000-0000-0000-000000000010','Linked','original description','stakeholder','low','draft',id,'linked notes',4 FROM users;
 INSERT INTO sprints(id,project_id,name,status,created_at) SELECT '00000000-0000-0000-0000-000000000201',id,'Old','active','2026-01-01' FROM users;
 INSERT INTO sprints(id,project_id,name,status,created_at) SELECT '00000000-0000-0000-0000-000000000202',id,'New','planning','2026-02-01' FROM users;
 INSERT INTO test_cases(id,project_id,requirement_id,title,priority,status,type,ai_generated) SELECT '00000000-0000-0000-0000-000000000301',id,'00000000-0000-0000-0000-000000000102','Case','medium','draft','manual',false FROM users;
 INSERT INTO test_case_drafts(id,project_id,requirement_id,suggested_by,test_type,payload) SELECT '00000000-0000-0000-0000-000000000302',id,'00000000-0000-0000-0000-000000000102',id,'manual','{}' FROM users;
 INSERT INTO sprint_items(id,sprint_id,requirement_id,item_type,title,status) VALUES('00000000-0000-0000-0000-000000000401','00000000-0000-0000-0000-000000000201','00000000-0000-0000-0000-000000000102','task','Req','todo');
 INSERT INTO releases(id,project_id,name,version,status) SELECT '00000000-0000-0000-0000-000000000501',id,'Release','1','planned' FROM users;`)
	upgradeTo(t, ctx, c, schema, "20260928_0014")
	testInt(t, ctx, c, "SELECT count(*) FROM legacy_id_map WHERE entity_type='requirement'", 4)
	testInt(t, ctx, c, "SELECT count(*) FROM work_items WHERE requirement_kind='solution_functional' AND resolution='done'", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM work_items child JOIN work_items parent ON parent.id=child.parent_id WHERE child.title='Child' AND parent.title='Epic'", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM work_item_links WHERE link_type='relates_to'", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM test_case_drafts WHERE work_item_id IS NOT NULL", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM work_items WHERE title='linked' AND priority='high' AND description LIKE '%原需求描述%'", 1)
	// Delete coverage to prove the destructive step refuses before any DDL.
	testExec(t, ctx, c, "DELETE FROM legacy_id_map WHERE legacy_id='00000000-0000-0000-0000-000000000104'")
	if _, e := Run(ctx, c, schema, "up", "20260928_0015"); e == nil || !strings.Contains(e.Error(), "refusing to drop") {
		t.Fatal(e)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM requirements", 4)
	testExec(t, ctx, c, `INSERT INTO legacy_id_map(id,entity_type,legacy_id,work_item_id) VALUES('00000000-0000-0000-0000-000000000904','requirement','00000000-0000-0000-0000-000000000104','00000000-0000-0000-0000-000000000010')`)
	upgradeTo(t, ctx, c, schema, "20260928_0015")
	testExec(t, ctx, c, `INSERT INTO issues(id,project_id,issue_key,issue_type,summary,status,priority,reporter_id,labels,ai_triage,requirement_id,sprint_id,test_case_id,release_id,related_work_item_id,source_key) SELECT '00000000-0000-0000-0000-000000000601',id,'OLD-1','incident','Incident','resolved','high',id,'legacy','triage','00000000-0000-0000-0000-000000000102','00000000-0000-0000-0000-000000000201','00000000-0000-0000-0000-000000000301','00000000-0000-0000-0000-000000000501','00000000-0000-0000-0000-000000000010','external:1' FROM users;`)
	upgradeTo(t, ctx, c, schema, "20260928_0016")
	testInt(t, ctx, c, "SELECT count(*) FROM work_items WHERE type='bug' AND resolution='done'", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM work_item_key_aliases WHERE key='OLD-1'", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM comments WHERE content LIKE '%迁移自原 AI 分诊%'", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM labels WHERE name='incident'", 1)
	// Unique source-key failure must roll back the new column and retain issues.
	testExec(t, ctx, c, `INSERT INTO issues(id,project_id,issue_key,issue_type,summary,status,priority,reporter_id,source_key) SELECT '00000000-0000-0000-0000-000000000602',id,'OLD-2','bug','Other','open','medium',id,'external:2' FROM users`)
	if _, e := Run(ctx, c, schema, "up", "20260928_0017"); e == nil {
		t.Fatal("unmapped issue was dropped")
	}
	testExec(t, ctx, c, "DELETE FROM issues WHERE issue_key='OLD-2'")
	upgradeTo(t, ctx, c, schema, "20260928_0017")
	testInt(t, ctx, c, "SELECT count(*) FROM work_items WHERE source_key='external:1'", 1)
	testExec(t, ctx, c, `INSERT INTO sprint_items(id,sprint_id,item_type,title,description,status,assignee_id,story_points) SELECT '00000000-0000-0000-0000-000000000402','00000000-0000-0000-0000-000000000201','task','Orphan','keep description','in_review',id,3 FROM users;
 INSERT INTO sprint_items(id,sprint_id,work_item_id,item_type,title,status,created_at) VALUES('00000000-0000-0000-0000-000000000403','00000000-0000-0000-0000-000000000201','00000000-0000-0000-0000-000000000010','task','Duplicate','todo','2026-01-01'),('00000000-0000-0000-0000-000000000404','00000000-0000-0000-0000-000000000201','00000000-0000-0000-0000-000000000010','task','Duplicate','todo','2026-01-02'),('00000000-0000-0000-0000-000000000405','00000000-0000-0000-0000-000000000202','00000000-0000-0000-0000-000000000010','task','Newer','todo','2026-01-03');
 INSERT INTO saved_filters(id,name,owner_id,is_shared,conditions,sort) SELECT '00000000-0000-0000-0000-000000000701','Filter',id,false,'[{"field":"project_id","operator":"eq","value":"00000000000000000000000000000001"},{"field":"title","operator":"contains","value":"legacy"}]','{"field":"updated_at","direction":"asc"}' FROM users;
 INSERT INTO saved_filters(id,name,owner_id,is_shared,conditions) SELECT '00000000-0000-0000-0000-000000000702','Unsupported',id,false,'[{"field":"tags","operator":"eq","value":"x"}]' FROM users;
 INSERT INTO activity_logs(id,project_id,user_id,action,entity_type,entity_id,entity_title,created_at) SELECT '00000000-0000-0000-0000-000000000801',id,id,'updated','project',id,'History','2026-01-01' FROM users;`)
	upgradeTo(t, ctx, c, schema, "20261001_0026")
	testInt(t, ctx, c, "SELECT count(*) FROM work_items WHERE source_summary='sprint_item_migration' AND title='Orphan' AND status='needs_validation' AND story_points=3", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM sprint_items WHERE work_item_id='00000000-0000-0000-0000-000000000010'", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM saved_filters WHERE rql IS NULL", 1)
	var rql string
	if e := c.QueryRow(ctx, "SELECT rql FROM saved_filters WHERE name='Filter'").Scan(&rql); e != nil || rql != "project = 'H' AND text ~ 'legacy' ORDER BY updated ASC" {
		t.Fatal(rql, e)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM workflow_statuses", 7)
	testInt(t, ctx, c, "SELECT event_sequence::integer FROM projects", 1)
	seedTimeline(t, ctx, c)
	upgradeTo(t, ctx, c, schema, "head")
	testInt(t, ctx, c, "SELECT count(*) FROM gantt_task_mappings", 5)
	testInt(t, ctx, c, "SELECT count(*) FROM gantt_task_mappings WHERE mapping_status='unmapped'", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM gantt_dependency_mappings WHERE mapping_status='projected'", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM gantt_dependency_mappings WHERE mapping_status='compatibility_only'", 3)
	testInt(t, ctx, c, "SELECT count(*) FROM milestones WHERE name='Milestone'", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM work_items WHERE source_summary='gantt_migration' AND completion_percentage=100", 2)
	if _, e := Run(ctx, c, schema, "down", "20261001_0026"); e == nil || !strings.Contains(e.Error(), "Cannot drop legacy Gantt mappings") {
		t.Fatal(e)
	}
	var version string
	if e := c.QueryRow(ctx, "SELECT version_num FROM alembic_version").Scan(&version); e != nil || version != "20261001_0027" {
		t.Fatal(version, e)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM gantt_task_mappings", 5)
}
func seedTimeline(t *testing.T, ctx context.Context, c *pgx.Conn) {
	t.Helper()
	for i, typ := range []string{"task", "summary", "milestone", "task", "task"} {
		id := fmt.Sprintf("00000000-0000-0000-0000-%012d", 1001+i)
		title := fmt.Sprintf("Gantt %d", i)
		if typ == "milestone" {
			title = "Milestone"
		}
		testExec(t, ctx, c, `INSERT INTO gantt_tasks(id,project_id,title,task_type,status,start_date,end_date,progress,sort_order) VALUES($1,'00000000-0000-0000-0000-000000000001',$2,$3,'completed','2026-02-01','2026-01-01',1.5,$4)`, id, title, typ, i)
	}
	testExec(t, ctx, c, `UPDATE gantt_tasks SET linked_entity_type='work_item',linked_entity_id='00000000-0000-0000-0000-000000099999' WHERE sort_order=3;UPDATE gantt_tasks SET linked_entity_type='work_item',linked_entity_id='00000000-0000-0000-0000-000000000010' WHERE sort_order=4;`)
	for i, edge := range [][3]int{{1001, 1002, 0}, {1002, 1001, 0}, {1001, 1003, 0}, {1001, 1005, 2}} {
		testExec(t, ctx, c, `INSERT INTO gantt_dependencies(id,predecessor_id,successor_id,dep_type,lag_days) VALUES($1,$2,$3,'finish_to_start',$4)`, fmt.Sprintf("00000000-0000-0000-0000-%012d", 2001+i), fmt.Sprintf("00000000-0000-0000-0000-%012d", edge[0]), fmt.Sprintf("00000000-0000-0000-0000-%012d", edge[1]), edge[2])
	}
}
