package store

import (
	"context"
	"encoding/json"
	"os"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/woyin/RDTools/backend-go/internal/testdb"
)

type githubLinkageTestEnv struct {
	ctx                context.Context
	pool               *pgxpool.Pool
	store              *Store
	userID             string
	projectID          string
	otherProjectID     string
	itemID             string
	otherItemID        string
	integrationID      string
	otherIntegrationID string
	repoID             string
	projectKey         string
}

func newGitHubLinkageTestEnv(t *testing.T) *githubLinkageTestEnv {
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
	env := &githubLinkageTestEnv{ctx: ctx, pool: pool, store: s}
	if err := pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role)
		VALUES(gen_random_uuid(),'e11-user','e11@example.test',true,'member') RETURNING id::text`).Scan(&env.userID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `INSERT INTO projects(id,key,name,status,owner_id)
		VALUES(gen_random_uuid(),'E11A','E11 Own','active',$1::uuid) RETURNING id::text`, env.userID).Scan(&env.projectID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `INSERT INTO projects(id,key,name,status,owner_id)
		VALUES(gen_random_uuid(),'E11B','E11 Other','active',$1::uuid) RETURNING id::text`, env.userID).Scan(&env.otherProjectID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `INSERT INTO work_items(id,project_id,number,title,description,type,status,priority,reporter_id,clarification_questions)
		VALUES(gen_random_uuid(),$1::uuid,7,'E11 item','desc','feature','needs_triage','high',$2::uuid,'[]'::json) RETURNING id::text`, env.projectID, env.userID).Scan(&env.itemID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `INSERT INTO work_items(id,project_id,number,title,description,type,status,priority,reporter_id,clarification_questions)
		VALUES(gen_random_uuid(),$1::uuid,1,'E11 other','desc','feature','needs_triage','high',$2::uuid,'[]'::json) RETURNING id::text`, env.otherProjectID, env.userID).Scan(&env.otherItemID); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `INSERT INTO work_item_key_aliases(id,key,work_item_id)
		VALUES(gen_random_uuid(),'E11X-99',$1::uuid)`, env.itemID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `INSERT INTO integrations(id,project_id,integration_type,name,config,enabled,webhook_token)
		VALUES(gen_random_uuid(),$1::uuid,'github','E11 GitHub',$2,true,gen_random_uuid()::text) RETURNING id::text`,
		env.projectID, `{"repo_url":"https://github.com/acme/e11.git","webhook_secret":"secret"}`).Scan(&env.integrationID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `INSERT INTO integrations(id,project_id,integration_type,name,config,enabled,webhook_token)
		VALUES(gen_random_uuid(),$1::uuid,'github','E11 other GitHub',$2,true,gen_random_uuid()::text) RETURNING id::text`,
		env.otherProjectID, `{"repo_url":"https://github.com/acme/e11.git"}`).Scan(&env.otherIntegrationID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `INSERT INTO repositories(id,project_id,name,url,default_branch)
		VALUES(gen_random_uuid(),$1::uuid,'e11','https://github.com/acme/e11.git','main') RETURNING id::text`,
		env.projectID).Scan(&env.repoID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `SELECT key FROM projects WHERE id=$1::uuid`, env.projectID).Scan(&env.projectKey); err != nil {
		t.Fatal(err)
	}
	return env
}

func (e *githubLinkageTestEnv) process(t *testing.T, d IntegrationDelivery) {
	t.Helper()
	tx, err := e.pool.Begin(e.ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback(e.ctx)
	if err := DispatchIntegrationDelivery(e.ctx, tx, d); err != nil {
		t.Fatal(err)
	}
	if err := tx.Commit(e.ctx); err != nil {
		t.Fatal(err)
	}
}

func (e *githubLinkageTestEnv) linkCount(t *testing.T, itemID string) int {
	t.Helper()
	var count int
	if err := e.pool.QueryRow(e.ctx, `SELECT count(*) FROM git_work_item_links WHERE project_id=$1::uuid AND work_item_id=$2::uuid`, e.projectID, itemID).Scan(&count); err != nil {
		t.Fatal(err)
	}
	return count
}

func (e *githubLinkageTestEnv) linkExists(t *testing.T, itemID, kind, external string) bool {
	t.Helper()
	var exists bool
	if err := e.pool.QueryRow(e.ctx, `SELECT EXISTS(SELECT 1 FROM git_work_item_links WHERE integration_id=$1::uuid AND project_id=$2::uuid AND work_item_id=$3::uuid AND link_type=$4 AND external_id=$5)`,
		e.integrationID, e.projectID, itemID, kind, external).Scan(&exists); err != nil {
		t.Fatal(err)
	}
	return exists
}

func TestE11GitHubLinkagePushPullRequestHeadSHAAndIdempotencyPG(t *testing.T) {
	env := newGitHubLinkageTestEnv(t)
	key := env.projectKey + "-7"
	headSHA := "abcdef1234567890abcdef1234567890abcdef12"
	otherSHA := "1111111111111111111111111111111111111111"
	push := map[string]any{
		"ref":        "refs/heads/feature/" + key,
		"after":      headSHA,
		"repository": map[string]any{"full_name": "acme/e11"},
		"commits": []any{
			map[string]any{"id": headSHA, "message": "fix " + key, "author": map[string]any{"name": "alice"}, "url": "https://github.com/acme/e11/commit/" + headSHA},
			map[string]any{"id": otherSHA, "message": "alias E11X-99 cross E11B-1", "author": map[string]any{"name": "bob"}},
		},
		"head_commit": map[string]any{"id": headSHA, "message": "fix " + key},
	}
	pushDelivery := IntegrationDelivery{Project: env.projectID, Integration: env.integrationID, Provider: "github", Event: "push", DeliveryID: "push-1", Payload: push}
	env.process(t, pushDelivery)
	if got := env.linkCount(t, env.itemID); got != 3 {
		t.Fatalf("push links = %d, want 3 (branch + two commits)", got)
	}
	for _, check := range []struct{ kind, external string }{
		{"branch", "feature/" + key},
		{"commit", headSHA},
		{"commit", otherSHA},
	} {
		if !env.linkExists(t, env.itemID, check.kind, check.external) {
			t.Fatalf("missing push link %s/%s", check.kind, check.external)
		}
	}
	if got := env.linkCount(t, env.otherItemID); got != 0 {
		t.Fatalf("cross-project links = %d, want 0", got)
	}
	pushDelivery.DeliveryID = "push-2"
	env.process(t, pushDelivery)
	if got := env.linkCount(t, env.itemID); got != 3 {
		t.Fatalf("duplicate push links = %d, want 3", got)
	}
	var pushEvents int
	if err := env.pool.QueryRow(env.ctx, `SELECT count(*) FROM integration_events WHERE integration_id=$1::uuid AND event_type='push' AND external_id=$2`, env.integrationID, headSHA).Scan(&pushEvents); err != nil || pushEvents != 1 {
		t.Fatalf("push events = %d err=%v", pushEvents, err)
	}

	prSHA := "2222222222222222222222222222222222222222"
	pr := map[string]any{
		"action":     "opened",
		"repository": map[string]any{"full_name": "acme/e11"},
		"pull_request": map[string]any{
			"number":   float64(42),
			"title":    key + " implement",
			"body":     "closes " + key,
			"html_url": "https://github.com/acme/e11/pull/42",
			"head":     map[string]any{"ref": "feature/" + key, "sha": prSHA},
			"user":     map[string]any{"login": "alice"},
		},
	}
	prDelivery := IntegrationDelivery{Project: env.projectID, Integration: env.integrationID, Provider: "github", Event: "pull_request", DeliveryID: "pr-1", Payload: pr}
	env.process(t, prDelivery)
	if got := env.linkCount(t, env.itemID); got != 5 {
		t.Fatalf("pr links = %d, want 5 (branch + 3 commits + pr)", got)
	}
	for _, check := range []struct{ kind, external string }{
		{"pull_request", "42"},
		{"commit", prSHA},
		{"branch", "feature/" + key},
	} {
		if !env.linkExists(t, env.itemID, check.kind, check.external) {
			t.Fatalf("missing pr link %s/%s", check.kind, check.external)
		}
	}
	prDelivery.DeliveryID = "pr-2"
	env.process(t, prDelivery)
	if got := env.linkCount(t, env.itemID); got != 5 {
		t.Fatalf("duplicate pr links = %d, want 5", got)
	}
	nextSHA := "3333333333333333333333333333333333333333"
	pr["action"] = "synchronize"
	pr["pull_request"].(map[string]any)["head"] = map[string]any{"ref": "feature/" + key, "sha": nextSHA}
	prDelivery.DeliveryID = "pr-3"
	env.process(t, prDelivery)
	if got := env.linkCount(t, env.itemID); got != 6 {
		t.Fatalf("synchronize links = %d, want 6", got)
	}
	if !env.linkExists(t, env.itemID, "commit", nextSHA) {
		t.Fatal("missing new PR head SHA commit link")
	}
	badRepo := map[string]any{
		"ref":        "refs/heads/feature/" + key,
		"after":      "4444444444444444444444444444444444444444",
		"repository": map[string]any{"full_name": "acme/other"},
		"commits":    []any{map[string]any{"id": "4444444444444444444444444444444444444444", "message": key}},
	}
	env.process(t, IntegrationDelivery{Project: env.projectID, Integration: env.integrationID, Provider: "github", Event: "push", DeliveryID: "push-wrong-repo", Payload: badRepo})
	if got := env.linkCount(t, env.itemID); got != 6 {
		t.Fatalf("wrong repo links = %d, want 6", got)
	}
	env.process(t, IntegrationDelivery{Project: env.projectID, Integration: env.otherIntegrationID, Provider: "github", Event: "pull_request", DeliveryID: "cross-integration", Payload: pr})
	if got := env.linkCount(t, env.itemID); got != 6 {
		t.Fatalf("cross-integration links = %d, want 6", got)
	}
	otherPR := map[string]any{
		"action":     "opened",
		"repository": map[string]any{"full_name": "acme/e11"},
		"pull_request": map[string]any{
			"number": float64(43), "title": "E11B-1 other", "head": map[string]any{"ref": "feature/E11B-1", "sha": "5555555555555555555555555555555555555555"},
		},
	}
	env.process(t, IntegrationDelivery{Project: env.otherProjectID, Integration: env.integrationID, Provider: "github", Event: "pull_request", DeliveryID: "cross-project", Payload: otherPR})
	if got := env.linkCount(t, env.otherItemID); got != 0 {
		t.Fatalf("cross-project PR links = %d, want 0", got)
	}
}

func TestE11GitHubLinkageCIChecksCompatibilityPG(t *testing.T) {
	env := newGitHubLinkageTestEnv(t)
	key := env.projectKey + "-7"
	headSHA := "abcdef1234567890abcdef1234567890abcdef12"
	prSHA := "2222222222222222222222222222222222222222"
	env.process(t, IntegrationDelivery{
		Project: env.projectID, Integration: env.integrationID, Provider: "github", Event: "push", DeliveryID: "ci-push",
		Payload: map[string]any{
			"ref":        "refs/heads/main",
			"after":      headSHA,
			"repository": map[string]any{"full_name": "acme/e11"},
			"commits":    []any{map[string]any{"id": headSHA, "message": "fix " + key}},
		},
	})
	env.process(t, IntegrationDelivery{
		Project: env.projectID, Integration: env.integrationID, Provider: "github", Event: "pull_request", DeliveryID: "ci-pr",
		Payload: map[string]any{
			"action":     "opened",
			"repository": map[string]any{"full_name": "acme/e11"},
			"pull_request": map[string]any{
				"number": float64(42), "title": key + " CI", "html_url": "https://github.com/acme/e11/pull/42",
				"head": map[string]any{"ref": "feature/" + key, "sha": prSHA},
			},
		},
	})
	if _, err := env.pool.Exec(env.ctx, `INSERT INTO delivery_check_attempts(id,integration_id,repository_id,pull_request_number,head_sha,check_name,provider_run_id,attempt_number,delivery_id,check_status,conclusion,details_url)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,42,$3,'build','run-1',1,'ci-1','completed','success','https://ci.example.test/1')`,
		env.integrationID, env.repoID, prSHA); err != nil {
		t.Fatal(err)
	}
	eventPayload, _ := json.Marshal(map[string]any{"commit": headSHA, "status": "success", "check_name": "build", "build_url": "https://ci.example.test/2"})
	if _, err := env.pool.Exec(env.ctx, `INSERT INTO integration_events(id,integration_id,event_type,external_id,payload,processed)
		VALUES(gen_random_uuid(),$1::uuid,'build_completed','run-2',$2,true)`, env.integrationID, string(eventPayload)); err != nil {
		t.Fatal(err)
	}
	evidence, err := env.store.CodingEvidence(env.ctx, env.itemID, env.projectID)
	if err != nil {
		t.Fatal(err)
	}
	if len(evidence.Branches) == 0 || len(evidence.Commits) < 2 || len(evidence.PullRequests) != 1 {
		t.Fatalf("links in evidence: branches=%d commits=%d prs=%d", len(evidence.Branches), len(evidence.Commits), len(evidence.PullRequests))
	}
	sources := map[string]bool{}
	for _, check := range evidence.CIChecks {
		sources[check.Source] = true
		if check.CommitSHA != prSHA && check.CommitSHA != headSHA {
			t.Fatalf("unexpected CI commit SHA %q", check.CommitSHA)
		}
	}
	if len(evidence.CIChecks) < 2 || !sources["check_attempt"] || !sources["integration_event"] {
		t.Fatalf("ci checks = %+v", evidence.CIChecks)
	}
}
