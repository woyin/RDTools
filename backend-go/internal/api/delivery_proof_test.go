package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func e13Request(t *testing.T, h *aiHarness, mux *http.ServeMux, itemID string) map[string]any {
	t.Helper()
	r := httptest.NewRequest(http.MethodGet, "/api/v1/ai-governance/work-items/"+itemID+"/coding-evidence", nil)
	r.Header.Set("Authorization", "Bearer "+h.Token)
	w := httptest.NewRecorder()
	mux.ServeHTTP(w, r)
	if w.Code != http.StatusOK {
		t.Fatalf("E13 coding-evidence status=%d body=%s", w.Code, w.Body.String())
	}
	var body map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &body); err != nil {
		t.Fatalf("E13 decode: %v body=%s", err, w.Body.String())
	}
	return body
}

func e13Mux(h *aiHarness) *http.ServeMux {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /api/v1/ai-governance/work-items/{work_item_id}/coding-evidence", h.Server.codingEvidence)
	return mux
}

func e13Cleanup(t *testing.T, h *aiHarness) {
	t.Helper()
	ctx := context.Background()
	queries := []string{
		`DELETE FROM delivery_check_attempts WHERE integration_id IN (SELECT id FROM integrations WHERE project_id=$1::uuid)`,
		`DELETE FROM integration_events WHERE integration_id IN (SELECT id FROM integrations WHERE project_id=$1::uuid)`,
		`DELETE FROM delivery_artifacts WHERE project_id=$1::uuid`,
		`DELETE FROM release_items WHERE release_id IN (SELECT id FROM releases WHERE project_id=$1::uuid)`,
		`DELETE FROM releases WHERE project_id=$1::uuid`,
		`DELETE FROM test_run_results WHERE run_id IN (SELECT id FROM test_runs WHERE project_id=$1::uuid)`,
		`DELETE FROM test_runs WHERE project_id=$1::uuid`,
		`DELETE FROM test_cases WHERE project_id=$1::uuid`,
		`DELETE FROM git_work_item_links WHERE project_id=$1::uuid`,
		`DELETE FROM repositories WHERE project_id=$1::uuid`,
		`DELETE FROM integrations WHERE project_id=$1::uuid`,
		`DELETE FROM work_item_dod_checks WHERE project_id=$1::uuid`,
		`DELETE FROM work_item_acceptance_evidence WHERE project_id=$1::uuid`,
	}
	t.Cleanup(func() {
		for _, q := range queries {
			if _, err := h.Pool.Exec(ctx, q, h.ProjectID); err != nil {
				t.Errorf("E13 cleanup %q: %v", q, err)
			}
		}
	})
}

func e13SeedIntegrationRepo(t *testing.T, h *aiHarness) (string, string) {
	t.Helper()
	ctx := context.Background()
	var integration, repo string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO integrations(id, project_id, integration_type, name, enabled, webhook_token)
		VALUES(gen_random_uuid(),$1::uuid,'github','e13 github',true,gen_random_uuid()::text) RETURNING id::text`, h.ProjectID).Scan(&integration); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO repositories(id, project_id, name, url, default_branch)
		VALUES(gen_random_uuid(),$1::uuid,'e13repo','https://github.com/acme/e13','main') RETURNING id::text`, h.ProjectID).Scan(&repo); err != nil {
		t.Fatal(err)
	}
	return integration, repo
}

func e13SeedLink(t *testing.T, h *aiHarness, integration, linkType, external, createdExpr string) {
	t.Helper()
	if _, err := h.Pool.Exec(context.Background(), `INSERT INTO git_work_item_links(id,integration_id,project_id,work_item_id,link_type,external_id,title,url,branch,author,metadata,created_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3::uuid,$4,$5,$6,'https://example.test/link','main','alice','{}'::json,`+createdExpr+`)`,
		integration, h.ProjectID, h.ItemID, linkType, external, "E13 "+linkType+" "+external); err != nil {
		t.Fatal(err)
	}
}

func e13Section(t *testing.T, body map[string]any, name string) map[string]any {
	t.Helper()
	proof, ok := body["delivery_proof"].(map[string]any)
	if !ok {
		t.Fatalf("E13 missing delivery_proof: %s", mustJSON(body))
	}
	section, ok := proof[name].(map[string]any)
	if !ok {
		t.Fatalf("E13 missing delivery_proof.%s: %s", name, mustJSON(proof))
	}
	return section
}

func mustJSON(v any) string {
	raw, _ := json.Marshal(v)
	return string(raw)
}

func TestE13DeliveryProofPassedAndTraceablePG(t *testing.T) {
	h := testingIsolatedHarness(t)
	e13Cleanup(t, h)
	mux := e13Mux(h)
	ctx := context.Background()
	integration, repo := e13SeedIntegrationRepo(t, h)
	const oldSHA = "1111111111111111111111111111111111111111"
	const newSHA = "2222222222222222222222222222222222222222"
	e13SeedLink(t, h, integration, "commit", oldSHA, "now() - interval '2 hours'")
	e13SeedLink(t, h, integration, "commit", newSHA, "now()")
	e13SeedLink(t, h, integration, "pull_request", "42", "now()")

	const secret = "e13-secret-value-9f3a"
	if _, err := h.Pool.Exec(ctx, `INSERT INTO delivery_check_attempts(id,integration_id,repository_id,pull_request_number,head_sha,check_name,provider_run_id,attempt_number,delivery_id,check_status,conclusion,details_url,completed_at,raw_summary)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,42,$3,'ci/test','run-1',1,'d-1','completed','success','https://ci.example.test/run/1?token=`+secret+`',now(),$4)`, integration, repo, newSHA, secret); err != nil {
		t.Fatal(err)
	}
	// Duplicate provider run as an integration event must be deduplicated.
	if _, err := h.Pool.Exec(ctx, `INSERT INTO integration_events(id,integration_id,event_type,external_id,payload,processed)
		VALUES(gen_random_uuid(),$1::uuid,'build_completed','run-1',$2,true)`,
		integration, `{"commit":"`+newSHA+`","check_name":"ci/test","status":"success","build_url":"https://ci.example.test/run/1"}`); err != nil {
		t.Fatal(err)
	}
	// Older commit failure is stale and must not fail the current delivery.
	if _, err := h.Pool.Exec(ctx, `INSERT INTO delivery_check_attempts(id,integration_id,repository_id,pull_request_number,head_sha,check_name,provider_run_id,attempt_number,delivery_id,check_status,conclusion,completed_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,42,$3,'ci/test','run-old',1,'d-old','completed','failure',now()-interval '2 hours')`, integration, repo, oldSHA); err != nil {
		t.Fatal(err)
	}
	var runID, caseID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO test_runs(id,project_id,work_item_id,name,status,summary,started_at,completed_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'E13 run','completed',$3,now(),now()) RETURNING id::text`, h.ProjectID, h.ItemID, secret).Scan(&runID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO test_run_results(id,run_id,work_item_id,status,actual_result,failure_analysis,executed_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'passed',$3,$4,now())`, runID, h.ItemID, secret, secret); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET acceptance_items='[{"id":"ac-1","text":"登录"},{"id":"ac-2","text":"审计"}]'::json WHERE id=$1::uuid`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO test_cases(id,project_id,work_item_id,title,priority,status,type,ai_generated,covered_acceptance_item_ids)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'E13 case','medium','active','functional',false,'["ac-1","ac-2","foreign"]'::json) RETURNING id::text`, h.ProjectID, h.ItemID).Scan(&caseID); err != nil {
		t.Fatal(err)
	}
	var releaseID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO releases(id,project_id,name,version,status,released_at,release_notes,risk_summary)
		VALUES(gen_random_uuid(),$1::uuid,'E13 release','1.0','released',now(),$2,$2) RETURNING id::text`, h.ProjectID, secret).Scan(&releaseID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO release_items(id,release_id,work_item_id,title,status,notes)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'E13 item','verified',$3)`, releaseID, h.ItemID, secret); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO delivery_artifacts(id,project_id,work_item_id,repository_id,created_by,attempt,kind,head_revision,sha256,size_bytes,storage_path,trust_source,manifest)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3::uuid,$4::uuid,1,'patch',$5,'abc123',12,$6,'trusted_runner',$7::json)`,
		h.ProjectID, h.ItemID, repo, h.UserID, newSHA, "/tmp/"+secret, `{"secret":"`+secret+`"}`); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO work_item_dod_checks(id,project_id,work_item_id,clause_key,status,author_id,verifier_id,seen_red_ref)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'independent_code_review','pending',$3::uuid,$4::uuid,'')`, h.ProjectID, h.ItemID, h.UserID, h.UserID); err != nil {
		t.Fatal(err)
	}

	body := e13Request(t, h, mux, h.ItemID)
	if raw := mustJSON(body["delivery_proof"]); strings.Contains(raw, secret) {
		t.Fatalf("E13 sensitive content leaked in delivery_proof: %s", raw)
	}
	proof := body["delivery_proof"].(map[string]any)
	if proof["status"] != "passed" {
		t.Fatalf("E13 overall status=%v body=%s", proof["status"], mustJSON(proof))
	}
	ci := e13Section(t, body, "ci")
	if ci["status"] != "passed" {
		t.Fatalf("E13 ci status=%v body=%s", ci["status"], mustJSON(ci))
	}
	checks, _ := ci["checks"].([]any)
	if len(checks) != 2 {
		t.Fatalf("E13 expected deduplicated 2 CI checks (latest+stale old), got %d: %s", len(checks), mustJSON(ci))
	}
	staleSeen, currentSeen := false, false
	for _, raw := range checks {
		check := raw.(map[string]any)
		if check["commit_sha"] == oldSHA {
			if check["stale"] != true {
				t.Fatalf("E13 old commit check not stale: %s", mustJSON(check))
			}
			staleSeen = true
		}
		if check["commit_sha"] == newSHA {
			if check["stale"] == true || check["state"] != "passed" {
				t.Fatalf("E13 latest check wrong: %s", mustJSON(check))
			}
			currentSeen = true
		}
	}
	if !staleSeen || !currentSeen {
		t.Fatalf("E13 missing expected CI rows: %s", mustJSON(ci))
	}
	tests := e13Section(t, body, "tests")
	if tests["status"] != "passed" {
		t.Fatalf("E13 tests status=%v body=%s", tests["status"], mustJSON(tests))
	}
	coverage := e13Section(t, body, "coverage")
	if coverage["status"] != "passed" || coverage["total"] != float64(2) || coverage["covered"] != float64(2) {
		t.Fatalf("E13 coverage wrong: %s", mustJSON(coverage))
	}
	release := e13Section(t, body, "release")
	if release["status"] != "passed" {
		t.Fatalf("E13 release status=%v body=%s", release["status"], mustJSON(release))
	}
	artifacts := e13Section(t, body, "artifacts")
	if artifacts["status"] != "passed" {
		t.Fatalf("E13 artifacts status=%v body=%s", artifacts["status"], mustJSON(artifacts))
	}
	var dodStatus string
	if err := h.Pool.QueryRow(ctx, `SELECT status FROM work_item_dod_checks WHERE project_id=$1::uuid AND work_item_id=$2::uuid`, h.ProjectID, h.ItemID).Scan(&dodStatus); err != nil {
		t.Fatal(err)
	}
	if dodStatus != "pending" {
		t.Fatalf("E13 must not modify DoD, got %s", dodStatus)
	}
}

func TestE13DeliveryProofUnknownAndMissingCoveragePG(t *testing.T) {
	h := testingIsolatedHarness(t)
	e13Cleanup(t, h)
	mux := e13Mux(h)
	body := e13Request(t, h, mux, h.ItemID)
	proof, ok := body["delivery_proof"].(map[string]any)
	if !ok || proof["status"] != "unknown" {
		t.Fatalf("E13 no-link proof must be unknown: %s", mustJSON(body))
	}
	for _, section := range []string{"ci", "tests", "coverage", "release", "artifacts"} {
		if got := e13Section(t, body, section)["status"]; got != "unknown" {
			t.Fatalf("E13 no-link %s status=%v", section, got)
		}
	}
	// A percentage in untrusted text must never be fabricated into coverage.
	if _, err := h.Pool.Exec(context.Background(), `UPDATE work_items SET acceptance_items='[{"id":"ac-1","text":"覆盖率 99%"}]'::json WHERE id=$1::uuid`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	body = e13Request(t, h, mux, h.ItemID)
	coverage := e13Section(t, body, "coverage")
	if coverage["status"] != "missing" || coverage["total"] != float64(1) || coverage["covered"] != float64(0) {
		t.Fatalf("E13 coverage must be missing without real test cases: %s", mustJSON(coverage))
	}
	if _, err := h.Pool.Exec(context.Background(), `INSERT INTO test_cases(id,project_id,work_item_id,title,priority,status,type,ai_generated,covered_acceptance_item_ids)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'case','medium','active','functional',false,'["ac-1"]'::json)`, h.ProjectID, h.ItemID); err != nil {
		t.Fatal(err)
	}
	body = e13Request(t, h, mux, h.ItemID)
	coverage = e13Section(t, body, "coverage")
	if coverage["status"] != "passed" || coverage["total"] != float64(1) || coverage["covered"] != float64(1) {
		t.Fatalf("E13 coverage should pass from real test case: %s", mustJSON(coverage))
	}
}

func TestE13DeliveryProofFailedAndStalePG(t *testing.T) {
	h := testingIsolatedHarness(t)
	e13Cleanup(t, h)
	mux := e13Mux(h)
	ctx := context.Background()
	integration, repo := e13SeedIntegrationRepo(t, h)
	const newSHA = "3333333333333333333333333333333333333333"
	const oldSHA = "4444444444444444444444444444444444444444"
	e13SeedLink(t, h, integration, "commit", oldSHA, "now() - interval '2 hours'")
	e13SeedLink(t, h, integration, "commit", newSHA, "now()")
	if _, err := h.Pool.Exec(ctx, `INSERT INTO delivery_check_attempts(id,integration_id,repository_id,pull_request_number,head_sha,check_name,provider_run_id,attempt_number,delivery_id,check_status,conclusion,completed_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,42,$3,'ci/test','run-fail',1,'d-fail','completed','failure',now())`, integration, repo, newSHA); err != nil {
		t.Fatal(err)
	}
	var runID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO test_runs(id,project_id,work_item_id,name,status,started_at,completed_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'E13 failed run','completed',now(),now()) RETURNING id::text`, h.ProjectID, h.ItemID).Scan(&runID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO test_run_results(id,run_id,work_item_id,status,executed_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'failed',now())`, runID, h.ItemID); err != nil {
		t.Fatal(err)
	}
	body := e13Request(t, h, mux, h.ItemID)
	proof := body["delivery_proof"].(map[string]any)
	if proof["status"] != "failed" {
		t.Fatalf("E13 failed overall expected failed: %s", mustJSON(proof))
	}
	if e13Section(t, body, "ci")["status"] != "failed" || e13Section(t, body, "tests")["status"] != "failed" {
		t.Fatalf("E13 ci/tests must fail: %s", mustJSON(proof))
	}

	// Remove the current failure: only an older commit has evidence -> stale.
	if _, err := h.Pool.Exec(ctx, `DELETE FROM delivery_check_attempts WHERE integration_id=$1::uuid AND head_sha=$2`, integration, newSHA); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO delivery_check_attempts(id,integration_id,repository_id,pull_request_number,head_sha,check_name,provider_run_id,attempt_number,delivery_id,check_status,conclusion,completed_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,42,$3,'ci/test','run-old',1,'d-old','completed','success',now()-interval '2 hours')`, integration, repo, oldSHA); err != nil {
		t.Fatal(err)
	}
	body = e13Request(t, h, mux, h.ItemID)
	ci := e13Section(t, body, "ci")
	if ci["status"] != "stale" {
		t.Fatalf("E13 old-only CI must be stale: %s", mustJSON(ci))
	}
}
