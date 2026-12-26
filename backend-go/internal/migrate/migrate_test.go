package migrate

import (
	"context"
	"fmt"
	"github.com/jackc/pgx/v5"
	"os"
	"strings"
	"testing"
	"time"
)

func TestHistory(t *testing.T) {
	g, e := History()
	if e != nil {
		t.Fatal(e)
	}
	if len(g.Order) != 98 {
		t.Fatalf("revisions=%d", len(g.Order))
	}
	if got := g.Heads(); len(got) != 1 || got[0] != "20261226_0051" {
		t.Fatal(got)
	}
	if len(g.Revisions["20260704_0011"].Parents) != 2 {
		t.Fatal("lost merge")
	}
	p, e := g.Plan([]string{"20261001_0034"}, "head", "up")
	if e != nil || strings.Join(p, ",") != "20261001_0035,20261117_0040,20261120_0041,20261223_0042,20261223_0043,20261223_0044,20261223_0045,20261223_0046,20261224_0047,20261224_0048,20261224_0049,20261225_0050,20261226_0051" {
		t.Fatal(p, e)
	}
	if _, e = g.Plan(nil, "head", "up"); e != nil {
		t.Fatal(e)
	}
	if _, e = g.Plan([]string{"bogus"}, "head", "up"); e == nil {
		t.Fatal("unknown accepted")
	}
}
func TestInvalidGraphs(t *testing.T) {
	for _, rs := range [][]Revision{{{ID: "a", Parents: []string{"missing"}}}, {{ID: "a", Parents: []string{"b"}}, {ID: "b", Parents: []string{"a"}}}, {{ID: "a"}, {ID: "a"}}} {
		if _, e := NewGraph(rs); e == nil {
			t.Fatal(rs)
		}
	}
}
func TestMergeFrontier(t *testing.T) {
	g, e := NewGraph([]Revision{{ID: "a"}, {ID: "b", Parents: []string{"a"}}, {ID: "c", Parents: []string{"a"}}, {ID: "m", Parents: []string{"b", "c"}}})
	if e != nil {
		t.Fatal(e)
	}
	s, e := g.closure([]string{"b", "c"})
	if e != nil || len(s) != 3 {
		t.Fatal(s, e)
	}
	s["m"] = true
	if h := g.heads(s); len(h) != 1 || h[0] != "m" {
		t.Fatal(h)
	}
	delete(s, "m")
	if h := g.heads(s); strings.Join(h, ",") != "b,c" {
		t.Fatal(h)
	}
	if _, e = g.closure([]string{"a", "b"}); e == nil {
		t.Fatal("non-frontier accepted")
	}
}

// Every statement runs in a newly created schema, never in a user's schema.
func testDB(t *testing.T) (context.Context, *pgx.Conn, string) {
	t.Helper()
	url := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if url == "" {
		t.Skip("RDTOOLS_TEST_DATABASE_URL not set; isolated PostgreSQL integration skipped")
	}
	ctx := context.Background()
	c, e := pgx.Connect(ctx, url)
	if e != nil {
		t.Fatal(e)
	}
	schema := fmt.Sprintf("rdtools_migrate_test_%d", time.Now().UnixNano())
	q := pgx.Identifier{schema}.Sanitize()
	if _, e = c.Exec(ctx, "CREATE SCHEMA "+q); e != nil {
		c.Close(ctx)
		t.Fatal(e)
	}
	t.Cleanup(func() {
		_, e := c.Exec(context.Background(), "DROP SCHEMA "+q+" CASCADE")
		if e != nil {
			t.Error(e)
		}
		c.Close(context.Background())
	})
	if _, e = c.Exec(ctx, "SELECT set_config('search_path',$1,false)", q+", pg_catalog"); e != nil {
		t.Fatal(e)
	}
	return ctx, c, schema
}
func TestPostgres0040(t *testing.T) {
	ctx, c, schema := testDB(t)
	_, e := c.Exec(ctx, `CREATE TABLE users(id UUID PRIMARY KEY);CREATE TABLE projects(id UUID PRIMARY KEY);CREATE TABLE work_items(id UUID PRIMARY KEY);CREATE TABLE ai_schedule_suggestions(id UUID PRIMARY KEY);CREATE TABLE ai_draft_adoptions(id UUID PRIMARY KEY);CREATE TABLE alembic_version(version_num VARCHAR(32) PRIMARY KEY);INSERT INTO alembic_version VALUES ('20261001_0035');`)
	if e != nil {
		t.Fatal(e)
	}
	if _, e = Run(ctx, c, schema, "up", "20261117_0040"); e != nil {
		t.Fatal(e)
	}
	id := "00000000-0000-0000-0000-000000000001"
	for _, table := range []string{"users", "projects", "work_items", "ai_schedule_suggestions"} {
		if _, e = c.Exec(ctx, "INSERT INTO "+table+" VALUES ($1)", id); e != nil {
			t.Fatal(e)
		}
	}
	cases := [][3]string{
		{"receipt", `INSERT INTO ai_schedule_adoptions(id,suggestion_id,operation_id,request_hash,decided_by) SELECT id,id,'op','hash',id FROM users`, `DELETE FROM ai_schedule_adoptions`},
		{"evidence", `INSERT INTO work_item_acceptance_evidence(id,project_id,work_item_id,kind,fingerprint,work_item_revision,created_by) SELECT id,id,id,'note','hash',1,id FROM users`, `DELETE FROM work_item_acceptance_evidence`},
		{"feedback", `INSERT INTO ai_draft_adoptions(id,quality_feedback) SELECT id,'null'::json FROM users`, `DELETE FROM ai_draft_adoptions`},
	}
	for _, tc := range cases {
		t.Run(tc[0], func(t *testing.T) {
			if _, e := c.Exec(ctx, tc[1]); e != nil {
				t.Fatal(e)
			}
			if _, e := Run(ctx, c, schema, "down", "20261001_0035"); e == nil {
				t.Fatal("data loss permitted")
			}
			var v string
			if e := c.QueryRow(ctx, "SELECT version_num FROM alembic_version").Scan(&v); e != nil || v != "20261117_0040" {
				t.Fatal(v, e)
			}
			var n int
			if e := c.QueryRow(ctx, "SELECT count(quality_feedback) FROM ai_draft_adoptions").Scan(&n); e != nil {
				t.Fatal("DDL occurred before refusal", e)
			}
			if _, e := c.Exec(ctx, tc[2]); e != nil {
				t.Fatal(e)
			}
		})
	}
	if _, e = Run(ctx, c, schema, "down", "20261001_0035"); e != nil {
		t.Fatal(e)
	}
	if _, e = Run(ctx, c, schema, "up", "20261117_0040"); e != nil {
		t.Fatal(e)
	}
	// A DDL failure late in the step must roll back tables and version together.
	if _, e = Run(ctx, c, schema, "down", "20261001_0035"); e != nil {
		t.Fatal(e)
	}
	if _, e = c.Exec(ctx, "ALTER TABLE ai_draft_adoptions ADD COLUMN quality_feedback JSON"); e != nil {
		t.Fatal(e)
	}
	if _, e = Run(ctx, c, schema, "up", "20261117_0040"); e == nil {
		t.Fatal("expected duplicate column failure")
	}
	var exists bool
	if e = c.QueryRow(ctx, "SELECT to_regclass('ai_schedule_adoptions') IS NOT NULL").Scan(&exists); e != nil || exists {
		t.Fatal("partial upgrade survived", exists, e)
	}
}
