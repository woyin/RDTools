package migrate

import (
	"strings"
	"testing"
)

func TestInitialPathPlan(t *testing.T) {
	g, e := History()
	if e != nil {
		t.Fatal(e)
	}
	p, e := g.Plan(nil, "20260729_0020", "up")
	if e != nil {
		t.Fatal(e)
	}
	if len(p) != 21 {
		t.Fatalf("initial path revisions=%d: %v", len(p), p)
	}
	if p[0] != "20260501_0001" || p[len(p)-1] != "20260729_0020" {
		t.Fatal(p)
	}
	if _, e = g.Plan(nil, "head", "up"); e != nil {
		t.Fatal(e)
	}
}
func TestPostgresInitialPath(t *testing.T) {
	ctx, c, schema := testDB(t)
	var e error
	// Walk one target at a time so branch creation and merge frontier are visible.
	for _, target := range []string{"20260501_0001", "20260502_0002", "20260520_0003", "856990c6b901", "a9fc4f038938", "bc1a2e4f5678", "cd3b5f67890a", "20260619_0008", "20260619_0009", "20260628_0010"} {
		if _, e := Run(ctx, c, schema, "up", target); e != nil {
			t.Fatalf("up %s: %v", target, e)
		}
	}
	// Up to merge executes the other branch (MFA) as well as merge's own DDL.
	if _, e := Run(ctx, c, schema, "up", "20260704_0011"); e != nil {
		t.Fatal(e)
	}
	if heads, e := Run(ctx, c, schema, "down", "20260628_0010"); e != nil || strings.Join(heads, ",") != "20260628_0010" {
		t.Fatal(heads, e)
	}
	// Apply the sibling branch through Run and persist its two-head frontier.
	if heads, e := Run(ctx, c, schema, "up", "ef4a7b890123"); e != nil || strings.Join(heads, ",") != "20260628_0010,ef4a7b890123" {
		t.Fatal(heads, e)
	}
	if heads, e := Run(ctx, c, schema, "status", ""); e != nil || strings.Join(heads, ",") != "20260628_0010,ef4a7b890123" {
		t.Fatal(heads, e)
	}
	if _, e = Run(ctx, c, schema, "up", "20260713_0015"); e != nil {
		t.Fatal(e)
	}
	if _, e = Run(ctx, c, schema, "down", "base"); e != nil {
		t.Fatal(e)
	}
	var n int
	if e = c.QueryRow(ctx, "SELECT count(*) FROM pg_tables WHERE schemaname=$1 AND tablename<>'alembic_version'", schema).Scan(&n); e != nil || n != 0 {
		t.Fatal("historical tables survived", n, e)
	}
	if _, e = Run(ctx, c, schema, "up", "20260729_0020"); e != nil {
		t.Fatal("second upgrade", e)
	}
	if _, e = Run(ctx, c, schema, "down", "20260713_0015"); e != nil {
		t.Fatal("0017 skipped-index downgrade bug fix", e)
	}
	if h, e := Run(ctx, c, schema, "status", ""); e != nil || strings.Join(h, ",") != "20260713_0015" {
		t.Fatal("0017 safe downgrade frontier", h, e)
	}
}
