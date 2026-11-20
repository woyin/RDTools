package api

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/execution"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestAgentApprovedRemotePullRequestPG(t *testing.T) {
	ctx := context.Background()
	h := wikiHarness(t)
	t.Cleanup(func() {
		for _, table := range []string{"delivery_publication_intents", "delivery_artifacts", "run_events", "agent_run_steps", "execution_jobs", "coding_agent_runs", "agent_runs", "approval_requests", "integrations", "repositories"} {
			if _, err := h.Pool.Exec(ctx, "DELETE FROM "+table); err != nil {
				t.Error(err)
			}
		}
	})
	mux := http.NewServeMux()
	h.Server.RegisterApprovalsRoutes(mux)
	h.Server.RegisterAIAgentsRoutes(mux)
	h.Server.RegisterDeliveryRoutes(mux)
	h.Handler = mux
	workspace := t.TempDir()
	git := func(args ...string) string {
		t.Helper()
		out, err := exec.Command("git", append([]string{"-C", workspace}, args...)...).CombinedOutput()
		if err != nil {
			t.Fatalf("git %s: %v: %s", args[0], err, out)
		}
		return strings.TrimSpace(string(out))
	}
	git("init", "-b", "main")
	git("config", "user.name", "Approval Test")
	git("config", "user.email", "approval@example.test")
	git("config", "commit.gpgsign", "false")
	file := filepath.Join(workspace, "result.txt")
	if err := os.WriteFile(file, []byte("before\n"), 0600); err != nil {
		t.Fatal(err)
	}
	git("add", ".")
	git("commit", "-m", "Initial")
	base, baseTree := git("rev-parse", "HEAD"), git("rev-parse", "HEAD^{tree}")
	if err := os.WriteFile(file, []byte("approved change\n"), 0600); err != nil {
		t.Fatal(err)
	}
	git("add", ".")
	targetTree, blob := git("write-tree"), git("rev-parse", ":result.txt")
	diff := git("diff", "--cached")
	const publishedHead = "2222222222222222222222222222222222222222"
	const prURL = "https://github.com/demo/repo/pull/7"
	var calls, pullPosts atomic.Int32
	var mu sync.Mutex
	var branch string
	github := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		defer mu.Unlock()
		calls.Add(1)
		if r.Header.Get("Authorization") != "Bearer unit-test-token" {
			t.Error("missing scoped integration credential")
			http.Error(w, "unauthorized", 401)
			return
		}
		path := strings.TrimPrefix(r.URL.Path, "/repos/demo/repo")
		var body map[string]any
		if r.Method == "POST" {
			if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
				t.Error(err)
				http.Error(w, "bad JSON", 400)
				return
			}
		}
		var response any
		code := 200
		switch {
		case r.Method == "GET" && path == "/pulls":
			response = []any{}
		case r.Method == "GET" && strings.HasPrefix(path, "/git/ref/heads/"):
			http.Error(w, "not found", 404)
			return
		case r.Method == "GET" && path == "/git/commits/"+base:
			response = map[string]any{"sha": base, "tree": map[string]any{"sha": baseTree}}
		case r.Method == "POST" && path == "/git/blobs":
			content, err := base64.StdEncoding.DecodeString(fmt.Sprint(body["content"]))
			if err != nil || string(content) != "approved change\n" || body["encoding"] != "base64" {
				t.Error("unapproved blob content")
				http.Error(w, "bad blob", 400)
				return
			}
			code = 201
			response = map[string]any{"sha": blob}
		case r.Method == "POST" && path == "/git/trees":
			if body["base_tree"] != baseTree {
				t.Error("wrong base tree")
			}
			entries, ok := body["tree"].([]any)
			if !ok || len(entries) != 1 || entries[0].(map[string]any)["path"] != "result.txt" || entries[0].(map[string]any)["sha"] != blob {
				t.Error("wrong approved tree delta")
			}
			code = 201
			response = map[string]any{"sha": targetTree}
		case r.Method == "POST" && path == "/git/commits":
			if body["tree"] != targetTree || !strings.Contains(fmt.Sprint(body["message"]), "rdtools-publication:") || fmt.Sprint(body["parents"]) != "["+base+"]" {
				t.Error("unbound commit")
			}
			code = 201
			response = map[string]any{"sha": publishedHead, "tree": map[string]any{"sha": targetTree}, "parents": []any{map[string]any{"sha": base}}}
		case r.Method == "POST" && path == "/git/refs":
			branch = strings.TrimPrefix(fmt.Sprint(body["ref"]), "refs/heads/")
			if !strings.HasPrefix(branch, "rdtools/publish/") || body["sha"] != publishedHead {
				t.Error("unbound publication branch")
			}
			code = 201
			response = map[string]any{"ref": "refs/heads/" + branch, "object": map[string]any{"sha": publishedHead}}
		case r.Method == "POST" && path == "/pulls":
			pullPosts.Add(1)
			if body["title"] != "Approved remote change" || body["base"] != "main" || body["head"] != branch || !strings.Contains(fmt.Sprint(body["body"]), "rdtools-publication:") {
				t.Error("PR not bound to approved content")
			}
			code = 201
			response = map[string]any{"number": 7, "html_url": prURL, "head": map[string]any{"sha": publishedHead, "ref": branch}, "base": map[string]any{"ref": "main"}}
		default:
			t.Errorf("unexpected external request %s %s", r.Method, path)
			http.Error(w, "unexpected", 400)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(code)
		json.NewEncoder(w).Encode(response)
	}))
	t.Cleanup(github.Close)
	seed := func(query string, args ...any) string {
		t.Helper()
		var id string
		if err := h.Pool.QueryRow(ctx, query, args...).Scan(&id); err != nil {
			t.Fatal(err)
		}
		return id
	}
	repo := seed(`INSERT INTO repositories(id,project_id,name,url,default_branch) VALUES(gen_random_uuid(),$1,'demo','https://github.com/demo/repo.git','main') RETURNING id`, h.ProjectID)
	run := seed(`INSERT INTO agent_runs(id,project_id,user_id,repository_id,goal,status,input_version,workspace_path) VALUES(gen_random_uuid(),$1,$2,$3,'Publish','running','v1',$4) RETURNING id`, h.ProjectID, h.UserID, repo, workspace)
	coding := seed(`INSERT INTO coding_agent_runs(id,project_id,user_id,repository_id,parent_run_id,agent_name,prompt,workspace_path,status,input_version) VALUES(gen_random_uuid(),$1,$2,$3,$4,'test','build',$5,'completed','v1') RETURNING id`, h.ProjectID, h.UserID, repo, run, workspace)
	version := "v1"
	artifact, err := h.Server.store.StoreDeliveryArtifact(ctx, authz.Principal{UserID: h.UserID, IsAdmin: true}, t.TempDir(), store.DeliveryArtifactInput{Project: h.ProjectID, Run: &coding, Repository: &repo, Attempt: 1, Kind: "diff", Content: []byte(diff), Head: &base, Base: &base, Tree: &targetTree, InputVersion: &version, Trust: "trusted_runner"})
	if err != nil {
		t.Fatal(err)
	}
	config := `{"repo_url":"demo/repo","token":"unit-test-token"}`
	seed(`INSERT INTO integrations(id,project_id,integration_type,name,config,enabled,webhook_token) VALUES(gen_random_uuid(),$1,'github','Publisher',$2,true,gen_random_uuid()::text) RETURNING id`, h.ProjectID, config)
	tx, err := h.Pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	approval, err := store.CreateAgentApprovalTx(ctx, tx, run, "open_pr", map[string]any{"project_id": h.ProjectID, "repository_id": repo, "coding_agent_run_id": coding, "title": "Approved remote change", "target_branch": "main", "remote_publish": true})
	if err != nil {
		tx.Rollback(ctx)
		t.Fatal(err)
	}
	if err = tx.Commit(ctx); err != nil {
		t.Fatal(err)
	}
	wikiObject(t, h, "POST", "/api/v1/approvals/"+approval+"/decision", map[string]any{"status": "approved", "risk_override_reason": "Explicitly approve the exact remote publication artifact and tree"}, 200)
	options := execution.DefaultOptions("remote-publication-test")
	options.Handlers = make(map[execution.HandlerKey]execution.JobHandler)
	execution.RegisterAgentJobHandlers(options.Handlers, h.Server.store, execution.AgentJobOptions{Config: h.Server.cfg, PublishBaseURL: github.URL, PublishClient: func(context.Context, string) (*http.Client, error) { return github.Client(), nil }})
	worker := execution.Worker{Pool: h.Pool, Store: h.Server.store, Options: options}
	if count, err := worker.PollOnce(ctx); err != nil || count != 1 {
		t.Fatalf("poll=%d err=%v", count, err)
	}
	completed := wikiObject(t, h, "GET", "/api/v1/ai/agents/runs/"+run, nil, 200)
	if completed["status"] != "completed" {
		t.Fatalf("approved remote run did not complete: %v", completed["status"])
	}
	var receipt map[string]any
	if err := json.Unmarshal([]byte(completed["answer"].(string)), &receipt); err != nil {
		t.Fatal(err)
	}
	publication := wikiObject(t, h, "GET", "/api/v1/delivery/publications/"+receipt["publication_id"].(string), nil, 200)
	if publication["status"] != "succeeded" || publication["provider_pr_url"] != prURL || publication["artifact_id"] != artifact.ID || publication["head_revision"] != publishedHead {
		t.Fatalf("invalid publication receipt: %v", publication)
	}
	steps := completed["steps"].([]any)
	if len(steps) != 1 || steps[0].(map[string]any)["tool"] != "open_pr" || !strings.Contains(fmt.Sprint(steps[0].(map[string]any)["observation"]), artifact.ID) {
		t.Fatal("approved publication checkpoint missing")
	}
	if count, err := worker.PollOnce(ctx); err != nil || count != 0 {
		t.Fatalf("replay poll=%d err=%v", count, err)
	}
	if pullPosts.Load() != 1 || calls.Load() == 0 {
		t.Fatalf("external PR posts=%d requests=%d", pullPosts.Load(), calls.Load())
	}
}
