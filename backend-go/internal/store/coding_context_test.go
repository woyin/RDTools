package store

import (
	"context"
	"os"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/woyin/RDTools/backend-go/internal/testdb"
)

// setupCodingContextStore opens a fresh isolated database with one user and portfolio.
func setupCodingContextStore(t *testing.T) (context.Context, *pgxpool.Pool, *Store, string, string) {
	t.Helper()
	raw := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if raw == "" {
		t.Skip("RDTOOLS_TEST_DATABASE_URL required")
	}
	ctx := context.Background()
	dsn, cleanup, err := testdb.Fresh(ctx, raw)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if e := cleanup(ctx); e != nil {
			t.Error(e)
		}
	})
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	s, err := Open(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(s.Close)
	var userID, portfolioID string
	if err = pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role)
		VALUES(gen_random_uuid(),'cc-user','cc-user@example.test',true,'member') RETURNING id::text`).Scan(&userID); err != nil {
		t.Fatal(err)
	}
	if err = pool.QueryRow(ctx, `INSERT INTO portfolios(id,name,key,status)
		VALUES(gen_random_uuid(),'CC Portfolio','CCP','active') RETURNING id::text`).Scan(&portfolioID); err != nil {
		t.Fatal(err)
	}
	return ctx, pool, s, userID, portfolioID
}

// TestCodingEvidenceSharedContextProjectPriorityPG verifies a foreign project's
// private context is excluded even when its portfolio matches the item's.
func TestCodingEvidenceSharedContextProjectPriorityPG(t *testing.T) {
	ctx, pool, s, userID, portfolioID := setupCodingContextStore(t)
	var ownProject, otherProject string
	if err := pool.QueryRow(ctx, `INSERT INTO projects(id,key,name,status,owner_id,portfolio_id)
		VALUES(gen_random_uuid(),'CCA','CC Own','active',$1::uuid,$2::uuid) RETURNING id::text`, userID, portfolioID).Scan(&ownProject); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `INSERT INTO projects(id,key,name,status,owner_id,portfolio_id)
		VALUES(gen_random_uuid(),'CCB','CC Other','active',$1::uuid,$2::uuid) RETURNING id::text`, userID, portfolioID).Scan(&otherProject); err != nil {
		t.Fatal(err)
	}
	for _, row := range []struct {
		projectID   any
		portfolioID any
		title       string
	}{
		{ownProject, portfolioID, "own project context"},
		{otherProject, portfolioID, "foreign project private context"},
		{nil, portfolioID, "portfolio shared context"},
		{nil, nil, "global shared context"},
	} {
		if _, err := pool.Exec(ctx, `INSERT INTO shared_contexts(id,project_id,portfolio_id,title,category,content)
			VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3,'constraint','content')`, row.projectID, row.portfolioID, row.title); err != nil {
			t.Fatal(err)
		}
	}
	item := WorkItem{ID: "00000000-0000-0000-0000-000000000001", ProjectID: &ownProject, Title: "CC item", Revision: 1}
	out, err := s.CodingContext(ctx, item, userID, true, 10, 1000)
	if err != nil {
		t.Fatal(err)
	}
	scopes := map[string]string{}
	for _, entry := range out.SharedContexts {
		scopes[entry.Title] = entry.Scope
	}
	if _, leaked := scopes["foreign project private context"]; leaked {
		t.Fatalf("foreign project private context leaked: %+v", out.SharedContexts)
	}
	if scopes["own project context"] != "project" {
		t.Fatalf("own project scope = %q, entries=%+v", scopes["own project context"], out.SharedContexts)
	}
	if scopes["portfolio shared context"] != "portfolio" {
		t.Fatalf("portfolio scope = %q, entries=%+v", scopes["portfolio shared context"], out.SharedContexts)
	}
	if scopes["global shared context"] != "global" || len(scopes) != 3 {
		t.Fatalf("unexpected shared contexts: %+v", scopes)
	}
}

// TestCodingEvidencePortfolioLookupErrorPG verifies project portfolio lookup
// failures are returned instead of silently falling back to an empty portfolio.
func TestCodingEvidencePortfolioLookupErrorPG(t *testing.T) {
	ctx, pool, s, userID, portfolioID := setupCodingContextStore(t)
	var projectID string
	if err := pool.QueryRow(ctx, `INSERT INTO projects(id,key,name,status,owner_id,portfolio_id)
		VALUES(gen_random_uuid(),'CCC','CC Broken','active',$1::uuid,$2::uuid) RETURNING id::text`, userID, portfolioID).Scan(&projectID); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `ALTER TABLE projects RENAME COLUMN portfolio_id TO portfolio_id_unavailable`); err != nil {
		t.Fatal(err)
	}
	item := WorkItem{ID: "00000000-0000-0000-0000-000000000002", ProjectID: &projectID, Title: "CC broken item", Revision: 1}
	if _, err := s.CodingContext(ctx, item, userID, true, 10, 1000); err == nil {
		t.Fatal("expected portfolio lookup error to be returned, got nil")
	}
}
