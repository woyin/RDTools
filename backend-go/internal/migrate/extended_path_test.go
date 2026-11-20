package migrate

import (
	"strings"
	"testing"
)

func TestPostgresExtendedPath(t *testing.T) {
	ctx, c, schema := testDB(t)
	if _, e := Run(ctx, c, schema, "up", "20260928_0013"); e != nil {
		t.Fatal("empty schema historical upgrade", e)
	}
	if _, e := Run(ctx, c, schema, "down", "20260729_0020"); e != nil {
		t.Fatal("historical downgrade", e)
	}
	if _, e := Run(ctx, c, schema, "up", "20260928_0013"); e != nil {
		t.Fatal("repeat historical upgrade", e)
	}
	if _, e := Run(ctx, c, schema, "up", "head"); e != nil {
		t.Fatal(e)
	}
}
func TestPostgresSuggestionJSON(t *testing.T) {
	ctx, c, schema := testDB(t)
	if _, e := Run(ctx, c, schema, "up", "01a4a4ac7091"); e != nil {
		t.Fatal(e)
	}
	_, e := c.Exec(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES('00000000-0000-0000-0000-000000000001','test','test',true,'admin');INSERT INTO projects(id,name,key,status,owner_id) SELECT id,'test','T','active',id FROM users;INSERT INTO ai_schedule_suggestions(id,project_id,suggested_by,suggestion) SELECT id,id,id,'bad json' FROM users;`)
	if e != nil {
		t.Fatal(e)
	}
	if _, e = Run(ctx, c, schema, "up", "20260811_0021"); e == nil || !strings.Contains(e.Error(), "invalid JSON payloads") {
		t.Fatal(e)
	}
	var typ string
	if e = c.QueryRow(ctx, "SELECT data_type FROM information_schema.columns WHERE table_schema=$1 AND table_name='ai_schedule_suggestions' AND column_name='suggestion'", schema).Scan(&typ); e != nil || typ != "text" {
		t.Fatal(typ, e)
	}
	if _, e = c.Exec(ctx, `UPDATE ai_schedule_suggestions SET suggestion='{"items":[1,true,null]}'`); e != nil {
		t.Fatal(e)
	}
	if _, e = Run(ctx, c, schema, "up", "20260811_0021"); e != nil {
		t.Fatal(e)
	}
	if _, e = Run(ctx, c, schema, "down", "01a4a4ac7091"); e != nil {
		t.Fatal(e)
	}
	var value string
	if e = c.QueryRow(ctx, "SELECT suggestion FROM ai_schedule_suggestions").Scan(&value); e != nil || value != `{"items":[1,true,null]}` {
		t.Fatal(value, e)
	}
}
func TestPostgresReconcileExisting(t *testing.T) {
	ctx, c, schema := testDB(t)
	for _, table := range reconciledTables {
		if _, e := c.Exec(ctx, "CREATE TABLE "+table+"(sentinel integer)"); e != nil {
			t.Fatal(e)
		}
	}
	if _, e := c.Exec(ctx, "CREATE TABLE alembic_version(version_num varchar(32) PRIMARY KEY);INSERT INTO alembic_version VALUES ('20260729_0020')"); e != nil {
		t.Fatal(e)
	}
	if _, e := Run(ctx, c, schema, "up", "01a4a4ac7091"); e != nil {
		t.Fatal("all-existing guard", e)
	}
	if _, e := c.Exec(ctx, "SELECT sentinel FROM assessment_templates"); e != nil {
		t.Fatal("existing tables were modified", e)
	}
}
