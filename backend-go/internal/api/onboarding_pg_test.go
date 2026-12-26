package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/security"
)

func onboardingHarness(t *testing.T) *aiHarness {
	t.Helper()
	h := wikiHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterWorkspaceRoutes(mux)
	h.Server.RegisterProjectCRUDRoutes(mux)
	h.Handler = mux
	return h
}

func onboardingObject(t *testing.T, w *httptest.ResponseRecorder) map[string]any {
	t.Helper()
	if w.Code != 200 {
		t.Fatalf("status=%d body=%s", w.Code, w.Body.String())
	}
	var out map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
		t.Fatal(err)
	}
	return out
}

func onboardingSteps(t *testing.T, body map[string]any) (bool, []string, []bool) {
	t.Helper()
	steps, ok := body["steps"].([]any)
	if !ok || len(steps) != 3 {
		t.Fatalf("steps=%v", body["steps"])
	}
	keys := make([]string, 0, 3)
	done := make([]bool, 0, 3)
	for _, raw := range steps {
		step := raw.(map[string]any)
		keys = append(keys, step["key"].(string))
		done = append(done, step["done"].(bool))
	}
	visible, ok := body["visible"].(bool)
	if !ok {
		t.Fatalf("visible=%v", body["visible"])
	}
	return visible, keys, done
}

func TestWorkspaceOnboardingPG(t *testing.T) {
	h := onboardingHarness(t)
	ctx := context.Background()
	do := func(token, method string, body any) *httptest.ResponseRecorder {
		return projectCRUDRequest(h, token, method, "/api/v1/workspace/onboarding", body)
	}

	// Unauthenticated requests are refused before any state is read or written.
	if w := projectCRUDRequest(h, "", "GET", "/api/v1/workspace/onboarding", nil); w.Code != 401 {
		t.Fatalf("unauthenticated GET=%d %s", w.Code, w.Body.String())
	}
	if w := projectCRUDRequest(h, "", "PUT", "/api/v1/workspace/onboarding", map[string]any{"visible": false}); w.Code != 401 {
		t.Fatalf("unauthenticated PUT=%d %s", w.Code, w.Body.String())
	}

	// The seeded harness user already has a project, membership and work item:
	// established users default hidden with every step derived from real data.
	visible, keys, done := onboardingSteps(t, onboardingObject(t, do(h.Token, "GET", nil)))
	if visible || strings.Join(keys, ",") != "project,members,work_items" || !done[0] || !done[1] || !done[2] {
		t.Fatalf("established user visible=%v keys=%v done=%v", visible, keys, done)
	}

	// A brand-new account sees the three-step guide by default.
	var freshID, freshToken string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),$1,$2,true,'member') RETURNING id::text`, "onb-"+harnessSuffix(t), "onb-"+harnessSuffix(t)+"@example.test").Scan(&freshID); err != nil {
		t.Fatal(err)
	}
	token, err := security.IssueToken(h.Server.cfg.JWTSecret, freshID, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	freshToken = token
	visible, _, done = onboardingSteps(t, onboardingObject(t, do(freshToken, "GET", nil)))
	if !visible || done[0] || done[1] || done[2] {
		t.Fatalf("fresh user visible=%v done=%v", visible, done)
	}

	// Skip persists for this account only; repeating the same PUT is idempotent.
	var otherID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),$1,$2,true,'member') RETURNING id::text`, "onb-other-"+harnessSuffix(t), "onb-other-"+harnessSuffix(t)+"@example.test").Scan(&otherID); err != nil {
		t.Fatal(err)
	}
	otherToken, err := security.IssueToken(h.Server.cfg.JWTSecret, otherID, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	visible, _, _ = onboardingSteps(t, onboardingObject(t, do(freshToken, "PUT", map[string]any{"visible": false})))
	if visible {
		t.Fatal("PUT visible=false was not persisted")
	}
	visible, _, _ = onboardingSteps(t, onboardingObject(t, do(freshToken, "GET", nil)))
	if visible {
		t.Fatal("GET did not keep persisted visible=false")
	}
	visible, _, _ = onboardingSteps(t, onboardingObject(t, do(freshToken, "PUT", map[string]any{"visible": false})))
	if visible {
		t.Fatal("repeated PUT visible=false was not idempotent")
	}
	visible, _, _ = onboardingSteps(t, onboardingObject(t, do(otherToken, "GET", nil)))
	if !visible {
		t.Fatal("skip leaked across accounts")
	}
	// Reopen persists too.
	visible, _, _ = onboardingSteps(t, onboardingObject(t, do(freshToken, "PUT", map[string]any{"visible": true})))
	if !visible {
		t.Fatal("PUT visible=true was not persisted")
	}
	visible, _, _ = onboardingSteps(t, onboardingObject(t, do(freshToken, "GET", nil)))
	if !visible {
		t.Fatal("GET did not keep reopened visible=true")
	}

	// Malformed visibility inputs are rejected with validation details.
	for _, w := range []*httptest.ResponseRecorder{
		do(freshToken, "PUT", map[string]any{}),
		do(freshToken, "PUT", map[string]any{"visible": nil}),
		do(freshToken, "PUT", map[string]any{"visible": "false"}),
	} {
		if w.Code != 422 || !strings.Contains(w.Body.String(), "visible") {
			t.Fatalf("invalid PUT=%d %s", w.Code, w.Body.String())
		}
	}

	// Steps follow real data: partial progress keeps default visibility, while
	// completing all three steps hides the unpersisted default.
	var partialID, partialToken string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),$1,$2,true,'member') RETURNING id::text`, "onb-partial-"+harnessSuffix(t), "onb-partial-"+harnessSuffix(t)+"@example.test").Scan(&partialID); err != nil {
		t.Fatal(err)
	}
	partialToken, err = security.IssueToken(h.Server.cfg.JWTSecret, partialID, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	var beforeProjects, beforeItems int
	if err := h.Pool.QueryRow(ctx, `SELECT (SELECT count(*) FROM projects),(SELECT count(*) FROM work_items)`).Scan(&beforeProjects, &beforeItems); err != nil {
		t.Fatal(err)
	}
	created := projectCRUDRequest(h, partialToken, "POST", "/api/v1/projects/", map[string]any{"name": "引导项目 " + harnessSuffix(t), "key": "OB" + strings.ToUpper(harnessSuffix(t)[:5])})
	if created.Code != 201 {
		t.Fatalf("create project=%d %s", created.Code, created.Body.String())
	}
	projectID := projectCRUDObjectResult(t, created)["id"].(string)
	visible, _, done = onboardingSteps(t, onboardingObject(t, do(partialToken, "GET", nil)))
	if !visible || !done[0] || done[1] || done[2] {
		t.Fatalf("partial user visible=%v done=%v", visible, done)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'owner')`, projectID, partialID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO work_items(id,title,description,type,status,priority,clarification_questions,project_id,reporter_id) VALUES(gen_random_uuid(),$1,'','task','needs_triage','high','[]'::json,$2::uuid,$3::uuid)`, "引导事项 "+harnessSuffix(t), projectID, partialID); err != nil {
		t.Fatal(err)
	}
	visible, _, done = onboardingSteps(t, onboardingObject(t, do(partialToken, "GET", nil)))
	if visible || !done[0] || !done[1] || !done[2] {
		t.Fatalf("completed default user visible=%v done=%v", visible, done)
	}
	visible, _, done = onboardingSteps(t, onboardingObject(t, do(partialToken, "PUT", map[string]any{"visible": true})))
	if !visible || !done[0] || !done[1] || !done[2] {
		t.Fatalf("reopened user visible=%v done=%v", visible, done)
	}
	var afterProjects, afterItems int
	if err := h.Pool.QueryRow(ctx, `SELECT (SELECT count(*) FROM projects),(SELECT count(*) FROM work_items)`).Scan(&afterProjects, &afterItems); err != nil {
		t.Fatal(err)
	}
	if beforeProjects+1 != afterProjects || beforeItems+1 != afterItems {
		t.Fatalf("onboarding mutated business rows: projects %d->%d items %d->%d", beforeProjects, afterProjects, beforeItems, afterItems)
	}
}
