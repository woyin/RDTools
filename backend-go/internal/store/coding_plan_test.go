package store

import (
	"context"
	"os"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/woyin/RDTools/backend-go/internal/testdb"
)

func TestE10CodingPlanStorePG(t *testing.T) {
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
	var userID, projectID, itemID, repoID string
	if err := pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role)
		VALUES(gen_random_uuid(),'e10-user','e10-user@example.test',true,'member') RETURNING id::text`).Scan(&userID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `INSERT INTO projects(id,key,name,status,owner_id)
		VALUES(gen_random_uuid(),'E10','E10 Project','active',$1::uuid) RETURNING id::text`, userID).Scan(&projectID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `INSERT INTO work_items(id,title,description,type,status,priority,clarification_questions,project_id,reporter_id,acceptance_criteria,execution_constraints)
		VALUES(gen_random_uuid(),'E10 事项','描述','feature','open','high','[]'::json,$1::uuid,$2::uuid,'验收标准','不得访问外部服务') RETURNING id::text`,
		projectID, userID).Scan(&itemID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `INSERT INTO repositories(id,project_id,name,url,default_branch)
		VALUES(gen_random_uuid(),$1::uuid,'e10','https://example.test/e10.git','main') RETURNING id::text`, projectID).Scan(&repoID); err != nil {
		t.Fatal(err)
	}
	item, err := s.WorkItemByID(ctx, itemID)
	if err != nil {
		t.Fatal(err)
	}
	plan, err := s.CodingPlan(ctx, item, userID, false, 8, 1500)
	if err != nil {
		t.Fatal(err)
	}
	if plan.Ready || len(plan.Blockers) == 0 {
		t.Fatalf("expected blockers for incomplete spec/dod: %+v", plan)
	}
	if plan.Draft.Payload.WorkItemID != itemID || plan.Draft.Payload.ProjectID == nil || *plan.Draft.Payload.ProjectID != projectID {
		t.Fatalf("draft binding missing: %+v", plan.Draft)
	}
	if plan.Draft.Payload.RepositoryID == nil || *plan.Draft.Payload.RepositoryID != repoID {
		t.Fatalf("draft repository missing: %+v", plan.Draft)
	}
	if !plan.RequiresApproval || plan.AutoExecute || plan.Draft.Executed || !plan.Draft.RequiresApproval {
		t.Fatalf("approval flags invalid: %+v", plan)
	}
	if len([]rune(plan.Draft.Payload.Prompt)) > 20000 {
		t.Fatal("prompt exceeded 20000 runes")
	}
	long := strings.Repeat("超长上下文", 4000) + " password=E10_SECRET"
	if _, err := pool.Exec(ctx, `UPDATE work_items SET execution_constraints=$2 WHERE id=$1::uuid`, itemID, long); err != nil {
		t.Fatal(err)
	}
	item, err = s.WorkItemByID(ctx, itemID)
	if err != nil {
		t.Fatal(err)
	}
	plan, err = s.CodingPlan(ctx, item, userID, false, 8, 1500)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(plan.Draft.Payload.Prompt, "E10_SECRET") || strings.Contains(plan.Objective, "E10_SECRET") {
		t.Fatalf("secret leaked into plan: %+v", plan)
	}
	if !plan.Redacted {
		t.Fatal("expected redacted flag")
	}
}
