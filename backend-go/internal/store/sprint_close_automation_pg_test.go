package store

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/testdb"
)

// sprintCloseTestStore opens a disposable, fully migrated database so the
// sprint-close automation path runs against real PostgreSQL.
func sprintCloseTestStore(t *testing.T) (*Store, context.Context) {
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
	db, err := Open(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(db.Close)
	return db, ctx
}

func seedSprintCloseProject(t *testing.T, db *Store, ctx context.Context, key string) (string, string) {
	t.Helper()
	var userID, projectID string
	if err := db.pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),$1,$2,true,'member') RETURNING id::text`, "sprint-close-"+key, "sprint-close-"+key+"@example.test").Scan(&userID); err != nil {
		t.Fatal(err)
	}
	if err := db.pool.QueryRow(ctx, `INSERT INTO projects(id,key,name,status,owner_id) VALUES(gen_random_uuid(),$1,$2,'active',$3::uuid) RETURNING id::text`, "SC"+key, "Sprint Close "+key, userID).Scan(&projectID); err != nil {
		t.Fatal(err)
	}
	if _, err := db.pool.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'owner')`, projectID, userID); err != nil {
		t.Fatal(err)
	}
	return userID, projectID
}

func activateSprintClosedRule(t *testing.T, db *Store, ctx context.Context, projectID, userID, name string) string {
	t.Helper()
	rule, err := db.CreateAutomationRule(ctx, projectID, userID, map[string]any{
		"name": name, "trigger": "sprint_closed", "action": "generate_ai_draft",
		"action_config": `{"kind":"retrospective_report"}`,
	})
	if err != nil {
		t.Fatal(err)
	}
	var doc map[string]any
	if err := json.Unmarshal(rule, &doc); err != nil {
		t.Fatal(err)
	}
	id := doc["id"].(string)
	if _, err := db.UpdateAutomationRule(ctx, id, map[string]any{"is_active": true}); err != nil {
		t.Fatal(err)
	}
	return id
}

func activeSprint(t *testing.T, db *Store, ctx context.Context, p authz.Principal, projectID, name string) Sprint {
	t.Helper()
	start, end := "2026-11-01", "2026-11-14"
	created, err := db.CreateSprint(ctx, p, SprintCreate{ProjectID: projectID, Name: name, StartDate: &start, EndDate: &end})
	if err != nil {
		t.Fatal(err)
	}
	started, err := db.StartSprint(ctx, p, created.ID)
	if err != nil {
		t.Fatal(err)
	}
	return started
}

func countRows(t *testing.T, db *Store, ctx context.Context, query string, args ...any) int {
	t.Helper()
	var count int
	if err := db.pool.QueryRow(ctx, query, args...).Scan(&count); err != nil {
		t.Fatal(err)
	}
	return count
}

// TestCompleteSprintEnqueuesClosedAutomationPG verifies the Q3 hook end to end:
// completing a sprint enqueues one retrospective job in the same transaction,
// a retried enqueue cannot duplicate it, the queued job is consumable by the
// automation executor, and an injected failure rolls the enqueue back with the
// closure.
func TestCompleteSprintEnqueuesClosedAutomationPG(t *testing.T) {
	db, ctx := sprintCloseTestStore(t)
	userID, projectID := seedSprintCloseProject(t, db, ctx, "a")
	p := authz.Principal{UserID: userID}
	ruleID := activateSprintClosedRule(t, db, ctx, projectID, userID, "迭代复盘")

	sprint := activeSprint(t, db, ctx, p, projectID, "迭代一")
	outcome, err := db.CompleteSprint(ctx, p, sprint.ID, "backlog", nil)
	if err != nil {
		t.Fatalf("complete sprint: %v", err)
	}
	if outcome.CompletedItems != 0 || outcome.UnfinishedItems != 0 {
		t.Fatalf("unexpected outcome: %+v", outcome)
	}

	// 1. closure -> enqueue: one pending job + one pending run bound to the sprint.
	jobFilter := `project_id=$1::uuid AND payload->>'trigger'='sprint_closed' AND payload->>'sprint_id'=$2`
	if got := countRows(t, db, ctx, `SELECT count(*) FROM execution_jobs WHERE `+jobFilter, projectID, sprint.ID); got != 1 {
		t.Fatalf("execution_jobs after close = %d, want 1", got)
	}
	if got := countRows(t, db, ctx, `SELECT count(*) FROM automation_runs WHERE rule_id=$1::uuid AND status='pending' AND source_ref=$2`, ruleID, "sprint_closed:"+sprint.ID); got != 1 {
		t.Fatalf("automation_runs after close = %d, want 1", got)
	}
	var jobID, key string
	var raw []byte
	if err := db.pool.QueryRow(ctx, `SELECT id::text,idempotency_key,payload FROM execution_jobs WHERE `+jobFilter, projectID, sprint.ID).Scan(&jobID, &key, &raw); err != nil {
		t.Fatal(err)
	}
	if got := countRows(t, db, ctx, `SELECT count(*) FROM automation_runs WHERE job_id=$1::uuid AND rule_id=$2::uuid AND idempotency_key=$3`, jobID, ruleID, key); got != 1 {
		t.Fatalf("automation run must bind the job idempotency key, got %d", got)
	}
	if countRows(t, db, ctx, `SELECT count(*) FROM sprints WHERE id=$1::uuid AND status='completed'`, sprint.ID) != 1 {
		t.Fatal("sprint must be completed")
	}

	// 2. no duplicates: re-running the enqueue on the same closed sprint adds nothing,
	// and closing the already-completed sprint is rejected without enqueueing.
	tx, err := db.pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	got, err := db.EnqueueSprintClosedAutomationTx(ctx, tx, projectID, sprint.ID, &userID)
	if err != nil {
		t.Fatal(err)
	}
	if got != 0 {
		t.Fatalf("re-enqueue inserted %d rows, want 0", got)
	}
	if err := tx.Commit(ctx); err != nil {
		t.Fatal(err)
	}
	if _, err := db.CompleteSprint(ctx, p, sprint.ID, "backlog", nil); err == nil {
		t.Fatal("closing a completed sprint must fail")
	}
	if got := countRows(t, db, ctx, `SELECT count(*) FROM execution_jobs WHERE `+jobFilter, projectID, sprint.ID); got != 1 {
		t.Fatalf("execution_jobs after retry = %d, want 1", got)
	}
	if got := countRows(t, db, ctx, `SELECT count(*) FROM automation_runs WHERE rule_id=$1::uuid`, ruleID); got != 1 {
		t.Fatalf("automation_runs after retry = %d, want 1", got)
	}

	// 3. consumable: the queued job runs through the automation executor and
	// produces a retrospective draft linked to the sprint.
	execTx, err := db.pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	generate := func(_ context.Context, _ []ai.Message, _ int) (ai.Completion, error) {
		tokens := 20
		return ai.Completion{
			Content: `{"summary":"复盘 {{period.start}}","highlights":[],"risks":[],"next_steps":[]}`,
			Usage:   ai.Usage{TotalTokens: &tokens},
		}, nil
	}
	result, err := db.ExecuteAIAutomationTx(ctx, execTx, jobID, projectID, key, raw, generate, "openai", "gpt-4o-mini")
	if err != nil || result.Status != "success" {
		t.Fatalf("execute sprint_closed automation: %+v err=%v", result, err)
	}
	if err := execTx.Commit(ctx); err != nil {
		t.Fatal(err)
	}
	var draftID, payload string
	if err := db.pool.QueryRow(ctx, `SELECT draft_id::text FROM automation_runs WHERE job_id=$1::uuid AND status='success'`, jobID).Scan(&draftID); err != nil {
		t.Fatal(err)
	}
	if err := db.pool.QueryRow(ctx, `SELECT payload::text FROM ai_drafts WHERE id=$1::uuid AND kind='project_report' AND source_ref=$2`, draftID, "retrospective:"+sprint.ID).Scan(&payload); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(payload, `"report_type":"retrospective"`) || !strings.Contains(payload, "复盘 2026-11-01") {
		t.Fatalf("retrospective draft payload: %s", payload)
	}

	// 4. rollback: an injected failure before commit leaves the sprint active and
	// rolls back the enqueue (no job, no run, no snapshot for the second sprint).
	sprint2 := activeSprint(t, db, ctx, p, projectID, "迭代二")
	sprintCompleteHook = func() error { return errors.New("injected failure") }
	_, err = db.CompleteSprint(ctx, p, sprint2.ID, "backlog", nil)
	sprintCompleteHook = nil
	if err == nil {
		t.Fatal("injected failure must abort the completion")
	}
	if countRows(t, db, ctx, `SELECT count(*) FROM sprints WHERE id=$1::uuid AND status='active'`, sprint2.ID) != 1 {
		t.Fatal("failed completion must leave the sprint active")
	}
	if got := countRows(t, db, ctx, `SELECT count(*) FROM execution_jobs WHERE `+jobFilter, projectID, sprint2.ID); got != 0 {
		t.Fatalf("rolled-back completion left %d execution_jobs", got)
	}
	if got := countRows(t, db, ctx, `SELECT count(*) FROM automation_runs WHERE source_ref=$1`, "sprint_closed:"+sprint2.ID); got != 0 {
		t.Fatalf("rolled-back completion left %d automation_runs", got)
	}
	if got := countRows(t, db, ctx, `SELECT count(*) FROM sprint_snapshots WHERE sprint_id=$1::uuid`, sprint2.ID); got != 0 {
		t.Fatalf("rolled-back completion left %d snapshots", got)
	}
}
