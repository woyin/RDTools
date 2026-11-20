package migrate

import (
	"reflect"
	"testing"
)

func TestLegacyLabels(t *testing.T) {
	got := legacyLabels(" Foo,foo;需求，key:value； BAR\nİ;ΟΣ")
	want := [][2]string{{"Foo", "foo"}, {"需求", "需求"}, {"BAR", "bar"}, {"İ", "i\u0307"}, {"ΟΣ", "ος"}}
	if !reflect.DeepEqual(got, want) {
		t.Fatal(got, want)
	}
}
func TestBackfillRank(t *testing.T) {
	for _, tc := range []struct {
		n    uint64
		want string
	}{{0, "000000"}, {61, "00000z"}, {62, "000010"}, {56800235583, "zzzzzz"}} {
		got, e := backfillRank(tc.n)
		if e != nil || got != tc.want {
			t.Fatal(tc, got, e)
		}
	}
	if _, e := backfillRank(56800235584); e == nil {
		t.Fatal("overflow accepted")
	}
}
func TestPostgresWorkItemBackfills(t *testing.T) {
	ctx, c, schema := testDB(t)
	if _, e := Run(ctx, c, schema, "up", "20260928_0008"); e != nil {
		t.Fatal(e)
	}
	_, e := c.Exec(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES('00000000-0000-0000-0000-000000000001','test','test',true,'admin');INSERT INTO projects(id,name,key,status,owner_id) SELECT id,'test','T','active',id FROM users;
 INSERT INTO work_items(id,project_id,title,type,status,priority,tags,clarification_questions) SELECT id,id,'one','subtask','needs_triage','medium','Foo,foo；需求;source:managed','[]'::json FROM users;
 INSERT INTO work_items(id,project_id,title,type,status,priority,tags,clarification_questions) SELECT '00000000-0000-0000-0000-000000000002',id,'two','story','needs_triage','medium','FOO;Bar','[]'::json FROM users;`)
	if e != nil {
		t.Fatal(e)
	}
	if _, e = Run(ctx, c, schema, "up", "20260928_0013"); e != nil {
		t.Fatal(e)
	}
	var n int
	if e = c.QueryRow(ctx, "SELECT count(*) FROM labels").Scan(&n); e != nil || n != 3 {
		t.Fatal(n, e)
	}
	if e = c.QueryRow(ctx, "SELECT count(*) FROM work_item_labels").Scan(&n); e != nil || n != 4 {
		t.Fatal(n, e)
	}
	if e = c.QueryRow(ctx, "SELECT next_work_item_number FROM projects").Scan(&n); e != nil || n != 3 {
		t.Fatal(n, e)
	}
	var rank string
	var number int
	if e = c.QueryRow(ctx, "SELECT rank,number FROM work_items ORDER BY number LIMIT 1").Scan(&rank, &number); e != nil || rank != "000000" || number != 1 {
		t.Fatal(rank, number, e)
	}
	if e = c.QueryRow(ctx, "SELECT count(*) FROM kanban_columns").Scan(&n); e != nil || n != 4 {
		t.Fatal(n, e)
	}
	if _, e = Run(ctx, c, schema, "down", "20260928_0008"); e != nil {
		t.Fatal(e)
	}
	if e = c.QueryRow(ctx, "SELECT count(*) FROM work_items WHERE type='task'").Scan(&n); e != nil || n != 2 {
		t.Fatal("new types not folded back", n, e)
	}
	if e = c.QueryRow(ctx, "SELECT count(*) FROM kanban_boards").Scan(&n); e != nil || n != 1 {
		t.Fatal("backfilled board removed", n, e)
	}
	if _, e = Run(ctx, c, schema, "up", "20260928_0013"); e != nil {
		t.Fatal(e)
	}
	if e = c.QueryRow(ctx, "SELECT count(*) FROM kanban_boards").Scan(&n); e != nil || n != 1 {
		t.Fatal("duplicate default board", n, e)
	}
}
