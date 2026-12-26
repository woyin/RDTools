package api

import (
	"context"
	"encoding/json"
	"net/http"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/security"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// agentTraceHarness returns a fresh database with the trace routes registered.
func agentTraceHarness(t *testing.T) *aiHarness {
	t.Helper()
	h := wikiHarness(t)
	cleanupTraceRows(t, h)
	mux := http.NewServeMux()
	h.Server.RegisterAgentTraceRoutes(mux)
	h.Handler = mux
	return h
}

// cleanupTraceRows removes rows the E28 tests create so the shared harness
// cleanup can delete the project and user without foreign-key conflicts.
func cleanupTraceRows(t *testing.T, h *aiHarness) {
	t.Helper()
	t.Cleanup(func() {
		for _, statement := range []string{
			`DELETE FROM run_events WHERE run_id IN (SELECT id FROM agent_runs WHERE project_id=$1::uuid)`,
			`DELETE FROM agent_run_steps WHERE run_id IN (SELECT id FROM agent_runs WHERE project_id=$1::uuid)`,
			`DELETE FROM ai_usage_records WHERE project_id=$1::uuid`,
			`DELETE FROM delivery_artifacts WHERE project_id=$1::uuid`,
			`DELETE FROM approval_requests WHERE project_id=$1::uuid`,
			`DELETE FROM execution_attempts WHERE job_id IN (SELECT id FROM execution_jobs WHERE project_id=$1::uuid)`,
			`DELETE FROM execution_jobs WHERE project_id=$1::uuid`,
			`DELETE FROM agent_runs WHERE project_id=$1::uuid`,
			`DELETE FROM coding_agent_runs WHERE project_id=$1::uuid`,
			`DELETE FROM role_permissions WHERE project_id=$1::uuid`,
			`DELETE FROM metric_anomalies WHERE project_id=$1::uuid`,
			`DELETE FROM anomaly_thresholds WHERE project_id=$1::uuid`,
		} {
			if _, err := h.Pool.Exec(context.Background(), statement, h.ProjectID); err != nil {
				t.Errorf("trace cleanup %q: %v", statement, err)
			}
		}
	})
}

// seedAgentRunTrace inserts one durable run with two attempts, two steps, one
// approval, one artifact and one usage record so the trace has every branch.
func seedAgentRunTrace(t *testing.T, h *aiHarness) string {
	t.Helper()
	ctx := context.Background()
	var runID, jobID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO agent_runs(id,project_id,user_id,goal,status,step_count,execution_mode,started_at,finished_at,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'追踪目标','completed',2,'durable',now()-interval '5 minutes',now()-interval '1 minute',now()-interval '6 minutes',now()) RETURNING id::text`, h.ProjectID, h.UserID).Scan(&runID); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO execution_jobs(id,project_id,agent_run_id,lineage_status,action,idempotency_key,payload,status,cancel_requested,attempt_count)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'bound','agent_run',$3,'{}'::json,'succeeded',false,2) RETURNING id::text`, h.ProjectID, runID, "agent_run:"+runID).Scan(&jobID); err != nil {
		t.Fatal(err)
	}
	var firstAttempt, secondAttempt string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO execution_attempts(id,job_id,attempt,lease_token,lease_owner,status,error_code,started_at,finished_at)
		VALUES(gen_random_uuid(),$1::uuid,1,gen_random_uuid(),'worker-a','failed','provider_timeout',now()-interval '4 minutes',now()-interval '3 minutes') RETURNING id::text`, jobID).Scan(&firstAttempt); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO execution_attempts(id,job_id,attempt,lease_token,lease_owner,status,started_at,finished_at)
		VALUES(gen_random_uuid(),$1::uuid,2,gen_random_uuid(),'worker-a','succeeded',now()-interval '2 minutes',now()-interval '1 minute') RETURNING id::text`, jobID).Scan(&secondAttempt); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO agent_run_steps(id,run_id,index,thought,tool,arguments_json,observation,error,step_status,job_id,attempt_id)
		VALUES(gen_random_uuid(),$1::uuid,0,'first thought','http_get','{"url":"https://example.test","token":"secret-value"}','first observation',NULL,'completed',$2::uuid,$3::uuid),
		(gen_random_uuid(),$1::uuid,1,'second thought','shell','{"cmd":"ls"}','second observation','boom','failed',$2::uuid,$4::uuid)`, runID, jobID, firstAttempt, secondAttempt); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO approval_requests(id,project_id,entity_type,entity_id,title,status,requester_id,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,'agent_run',$2::uuid,'发布审批','approved',$3::uuid,now(),now())`, h.ProjectID, runID, h.UserID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO delivery_artifacts(id,project_id,run_id,attempt,created_by,kind,sha256,size_bytes,storage_path,attempt_id)
		VALUES(gen_random_uuid(),$1::uuid,NULL,2,$2::uuid,'patch',$3,128,'artifacts/patch.tar',$4::uuid)`, h.ProjectID, h.UserID, harnessSuffix(t), secondAttempt); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO ai_usage_records(id,call_id,project_id,run_id,task_type,provider,model,total_tokens,cost_usd)
		VALUES(gen_random_uuid(),$1,$2::uuid,$3::uuid,'agent_run','mock','gpt-4o-mini',150,0.0125)`, "trace-"+harnessSuffix(t), h.ProjectID, runID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO run_events(id,run_id,attempt,seq,type,payload)
		VALUES(gen_random_uuid(),$1::uuid,1,1,'queued','{"status":"pending"}'),
		(gen_random_uuid(),$1::uuid,2,2,'completed','{"status":"completed"}')`, runID); err != nil {
		t.Fatal(err)
	}
	return runID
}

func TestAgentTracePG(t *testing.T) {
	h := agentTraceHarness(t)
	runID := seedAgentRunTrace(t, h)
	base := "/api/v1/agent-runs"
	trace := wikiObject(t, h, "GET", base+"/"+runID+"/trace", nil, 200)
	if len(trace["steps"].([]any)) != 2 || len(trace["attempts"].([]any)) != 2 {
		t.Fatalf("steps/attempts: %v", trace)
	}
	summary := trace["summary"].(map[string]any)
	if summary["step_count"] != float64(2) || summary["failed_step_count"] != float64(1) || summary["retry_count"] != float64(1) {
		t.Fatalf("summary: %v", summary)
	}
	// B3: an owner without an explicit ai_finops grant must not see cost or token usage.
	if summary["total_tokens"] != nil || summary["cost_usd"] != nil {
		t.Fatalf("owner without ai_finops grant leaked usage: %v", summary)
	}
	if summary["duration_ms"].(float64) <= 0 {
		t.Fatalf("duration: %v", summary)
	}
	step := trace["steps"].([]any)[0].(map[string]any)
	if step["job_id"] == nil || step["attempt_id"] == nil || step["effect_attempt_id"] != nil {
		t.Fatalf("step lineage: %v", step)
	}
	arguments := step["arguments"].(map[string]any)
	if arguments["token"] != "***" || arguments["url"] != "https://example.test" {
		t.Fatalf("arguments not redacted: %v", arguments)
	}
	if len(trace["approvals"].([]any)) != 1 || len(trace["artifacts"].([]any)) != 1 {
		t.Fatalf("approvals/artifacts: %v", trace)
	}
	if _, leaked := trace["run"].(map[string]any)["steps"]; leaked {
		t.Fatal("run must not duplicate steps")
	}

	events := wikiObjectList(t, h, base+"/"+runID+"/events?after_seq=0")
	if len(events) != 2 || events[0]["kind"] != "queued" || events[1]["kind"] != "completed" {
		t.Fatalf("events: %v", events)
	}
	payload := events[1]["payload"].(map[string]any)
	if payload["status"] != "completed" {
		t.Fatalf("event payload: %v", payload)
	}
	if tail := wikiObjectList(t, h, base+"/"+runID+"/events?after_seq=1"); len(tail) != 1 {
		t.Fatalf("after_seq filter: %v", tail)
	}

	listing := wikiObject(t, h, "GET", base+"?project_id="+h.ProjectID, nil, 200)
	if listing["total"] != float64(1) {
		t.Fatalf("listing: %v", listing)
	}
	if filtered := wikiObject(t, h, "GET", base+"?status=failed", nil, 200); filtered["total"] != float64(0) {
		t.Fatalf("status filter: %v", filtered)
	}
	if filtered := wikiObject(t, h, "GET", base+"?error_code=provider_timeout", nil, 200); filtered["total"] != float64(0) {
		t.Fatalf("error filter: %v", filtered)
	}
	w := projectCRUDRequest(h, h.Token, "GET", base+"?project_id=not-a-uuid", nil)
	projectCRUDExpect(t, w, 422)
	w = projectCRUDRequest(h, h.Token, "GET", base+"/"+runID+"/events?after_seq=abc", nil)
	projectCRUDExpect(t, w, 422)

	var outsider string
	if err := h.Pool.QueryRow(context.Background(), `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),$1,$2,true,'member') RETURNING id::text`, "trace-"+harnessSuffix(t), "trace-"+harnessSuffix(t)+"@example.test").Scan(&outsider); err != nil {
		t.Fatal(err)
	}
	outsiderToken, err := security.IssueToken(h.Server.cfg.JWTSecret, outsider, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	for _, path := range []string{base + "/" + runID + "/trace", base + "/" + runID + "/events", base + "?project_id=" + h.ProjectID} {
		w := projectCRUDRequest(h, outsiderToken, "GET", path, nil)
		if w.Code != 403 {
			t.Fatalf("non-member %s: %d %s", path, w.Code, w.Body.String())
		}
	}
	missing := base + "/00000000-0000-0000-0000-0000000000ff/trace"
	w = projectCRUDRequest(h, h.Token, "GET", missing, nil)
	projectCRUDExpect(t, w, 404)

	// B3 negative: a plain project member with projects.view still sees null usage.
	memberToken, memberID := traceUserToken(t, h, "member")
	if _, err := h.Pool.Exec(context.Background(), `INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'member')`, h.ProjectID, memberID); err != nil {
		t.Fatal(err)
	}
	memberTrace := wikiObject(t, h, "GET", base+"/"+runID+"/trace", nil, 200)
	memberSummary := memberTrace["summary"].(map[string]any)
	if memberSummary["total_tokens"] != nil || memberSummary["cost_usd"] != nil {
		t.Fatalf("member without ai_finops grant leaked usage: %v", memberSummary)
	}
	if memberSummary["step_count"] != float64(2) {
		t.Fatalf("member summary lost non-finops fields: %v", memberSummary)
	}
	_ = memberToken

	// B3 positive: an explicit ai_finops view grant restores the usage summary.
	if _, err := h.Pool.Exec(context.Background(), `INSERT INTO role_permissions(id,project_id,role,resource,action,allowed) VALUES(gen_random_uuid(),$1::uuid,'owner','ai_finops','view',true)`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	granted := wikiObject(t, h, "GET", base+"/"+runID+"/trace", nil, 200)
	grantedSummary := granted["summary"].(map[string]any)
	if grantedSummary["total_tokens"] != float64(150) || grantedSummary["cost_usd"] != 0.0125 {
		t.Fatalf("ai_finops grant did not restore usage summary: %v", grantedSummary)
	}

	// B3 positive: a platform admin can always read the usage summary.
	adminToken, _ := traceUserToken(t, h, "admin")
	adminTrace := wikiObject(t, h, "GET", base+"/"+runID+"/trace", nil, 200)
	adminSummary := adminTrace["summary"].(map[string]any)
	if adminSummary["total_tokens"] != float64(150) || adminSummary["cost_usd"] != 0.0125 {
		t.Fatalf("admin usage summary: %v", adminSummary)
	}
	_ = adminToken
}

// traceUserToken inserts a user with the given platform role and returns a token and id.
func traceUserToken(t *testing.T, h *aiHarness, role string) (string, string) {
	t.Helper()
	suffix := harnessSuffix(t)
	var id string
	if err := h.Pool.QueryRow(context.Background(), `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),$1,$2,true,$3) RETURNING id::text`, "trace-"+role+"-"+suffix, "trace-"+role+"-"+suffix+"@example.test", role).Scan(&id); err != nil {
		t.Fatal(err)
	}
	token, err := security.IssueToken(h.Server.cfg.JWTSecret, id, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	return token, id
}

// TestAgentTraceNestedSecretRedactionPG proves nested maps/arrays and inline
// secret patterns are masked in durable steps, events and coding event payloads.
func TestAgentTraceNestedSecretRedactionPG(t *testing.T) {
	h := agentTraceHarness(t)
	runID := seedAgentRunTrace(t, h)
	ctx := context.Background()
	secretAuth := "faketok-auth-0001"
	secretCookie := "faketok-cookie-0002"
	secretNote := "faketok-note-0003"
	secretObs := "faketok-obs-0004"
	arguments := map[string]any{
		"url": "https://example.test",
		"nested": map[string]any{
			"access_token":  "nested-access-value",
			"refresh_token": "nested-refresh-value",
			"client_secret": "nested-client-secret",
			"headers": map[string]any{
				"x-api-key":     "header-api-key-value",
				"Authorization": secretAuth,
				"Cookie":        secretCookie,
			},
		},
		"items": []any{
			map[string]any{"credentials": "cred-raw-value", "profile": map[string]any{"db_passwd": "raw-passwd-value"}},
			map[string]any{"note": "Authorization: " + "Bearer " + secretNote},
			map[string]any{"note": "api_key=fake-inline-key-olvvjgws"},
		},
	}
	encoded, err := json.Marshal(arguments)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE agent_run_steps SET arguments_json=$2, observation=$3, error=$4 WHERE run_id=$1::uuid AND index=0`,
		runID, string(encoded), "curl -H 'Authorization: "+"Bearer "+secretObs+"' https://api.example.test", "upstream failed token=plain-token-delta"); err != nil {
		t.Fatal(err)
	}
	eventPayload := `{"status":"completed","usage":{"total_tokens":12},"nested":{"set-cookie":"cookie-secret-epsilon","refresh_token":"event-refresh-value"},"note":"db_passwd=hunter2"}`
	if _, err := h.Pool.Exec(ctx, `UPDATE run_events SET payload=$2::json WHERE run_id=$1::uuid AND seq=2`, runID, eventPayload); err != nil {
		t.Fatal(err)
	}

	trace := wikiObject(t, h, "GET", "/api/v1/agent-runs/"+runID+"/trace", nil, 200)
	step := trace["steps"].([]any)[0].(map[string]any)
	args := step["arguments"].(map[string]any)
	if args["url"] != "https://example.test" {
		t.Fatalf("non-secret url changed: %v", args["url"])
	}
	nested := args["nested"].(map[string]any)
	for _, key := range []string{"access_token", "refresh_token", "client_secret"} {
		if nested[key] != "***" {
			t.Fatalf("nested %s not masked: %v", key, nested[key])
		}
	}
	headers := nested["headers"].(map[string]any)
	for _, key := range []string{"x-api-key", "Authorization", "Cookie"} {
		if headers[key] != "***" {
			t.Fatalf("nested header %s not masked: %v", key, headers[key])
		}
	}
	items := args["items"].([]any)
	first := items[0].(map[string]any)
	if first["credentials"] != "***" {
		t.Fatalf("credentials key not masked: %v", first)
	}
	profile := first["profile"].(map[string]any)
	if profile["db_passwd"] != "***" {
		t.Fatalf("nested db_passwd key not masked: %v", profile)
	}
	notes := []string{items[1].(map[string]any)["note"].(string), items[2].(map[string]any)["note"].(string)}
	for _, raw := range notes {
		for _, leaked := range []string{secretNote, "fake-inline-key-olvvjgws"} {
			if strings.Contains(raw, leaked) {
				t.Fatalf("inline secret leaked: %q", raw)
			}
		}
		if !strings.Contains(raw, "***") {
			t.Fatalf("inline secret not masked: %q", raw)
		}
	}
	for _, raw := range []any{step["observation"], step["error"]} {
		text, _ := raw.(string)
		for _, leaked := range []string{secretObs, "plain-token-delta"} {
			if strings.Contains(text, leaked) {
				t.Fatalf("inline secret leaked in step text: %q", text)
			}
		}
		if !strings.Contains(text, "***") {
			t.Fatalf("inline secret not masked in step text: %q", text)
		}
	}
	events := wikiObjectList(t, h, "/api/v1/agent-runs/"+runID+"/events?after_seq=0")
	payload := events[1]["payload"].(map[string]any)
	if payload["status"] != "completed" {
		t.Fatalf("event status changed: %v", payload)
	}
	if payload["usage"].(map[string]any)["total_tokens"] != float64(12) {
		t.Fatalf("non-secret usage changed: %v", payload)
	}
	eventNested := payload["nested"].(map[string]any)
	for _, key := range []string{"set-cookie", "refresh_token"} {
		if eventNested[key] != "***" {
			t.Fatalf("event nested %s not masked: %v", key, eventNested[key])
		}
	}
	if note, _ := payload["note"].(string); strings.Contains(note, "hunter2") || !strings.Contains(note, "***") {
		t.Fatalf("event inline secret not masked: %q", note)
	}

	// Coding run events go through NormalizeAgentRun's nested payload sanitizer.
	var codingRunID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO coding_agent_runs(id,project_id,user_id,agent_name,prompt,workspace_path,status)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'codex','fix','/workspace','completed') RETURNING id::text`, h.ProjectID, h.UserID).Scan(&codingRunID); err != nil {
		t.Fatal(err)
	}
	codingPayload := `{"type":"tool","arguments":{"apiKey":"coding-api-key","nested":{"private_key":"coding-private-key"}},"message":"Bearer coding-bearer-98765"}`
	if _, err := h.Pool.Exec(ctx, `INSERT INTO coding_agent_run_events(id,run_id,seq,kind,payload) VALUES(gen_random_uuid(),$1::uuid,1,'tool',$2)`, codingRunID, codingPayload); err != nil {
		t.Fatal(err)
	}
	codingEvents := wikiObjectList(t, h, "/api/v1/agent-runs/"+codingRunID+"/events?after_seq=0")
	if len(codingEvents) != 1 {
		t.Fatalf("coding events: %v", codingEvents)
	}
	codingEventPayload := codingEvents[0]["payload"].(map[string]any)
	codingArgs := codingEventPayload["arguments"].(map[string]any)
	if codingArgs["apiKey"] != "***" || codingArgs["nested"].(map[string]any)["private_key"] != "***" {
		t.Fatalf("coding nested keys not masked: %v", codingArgs)
	}
	if message, _ := codingEventPayload["message"].(string); strings.Contains(message, "coding-bearer-98765") || !strings.Contains(message, "***") {
		t.Fatalf("coding inline bearer not masked: %q", message)
	}
}

// TestRedactAgentValuePatterns covers inline credential patterns and non-secret preservation.
func TestRedactAgentValuePatterns(t *testing.T) {
	input := map[string]any{
		"total_tokens": 42,
		"note":         "Authorization: Bearer inline-bearer-abc123 and api_key=sk-inlinekey-hvaffqiq",
		"jwt":          "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.fake-signature-abc",
		"dsn":          "https://user:rawdbpass-cpxl6tli@db.example.test/app",
		"pem":          "-----BEGIN " + "RSA PRIVATE KEY-----\n" + "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n" + "-----END RSA PRIVATE KEY-----",
		"nested":       []any{map[string]any{"set-cookie": "cookie-secret-epsilon", "msg": "token=raw-token-value"}},
	}
	out := store.RedactAgentValue(input).(map[string]any)
	if out["total_tokens"] != 42 {
		t.Fatalf("non-secret total_tokens changed: %v", out["total_tokens"])
	}
	for _, key := range []string{"note", "jwt", "dsn", "pem"} {
		text, _ := out[key].(string)
		if !strings.Contains(text, "***") {
			t.Fatalf("%s not redacted: %q", key, text)
		}
		for _, leaked := range []string{"inline-bearer-abc123", "sk-inlinekey-hvaffqiq", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.fake-signature-abc", "rawdbpass-cpxl6tli", "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC", "raw-token-value", "cookie-secret-epsilon"} {
			if strings.Contains(text, leaked) {
				t.Fatalf("%s leaked %q: %q", key, leaked, text)
			}
		}
	}
	nested := out["nested"].([]any)[0].(map[string]any)
	if nested["set-cookie"] != "***" || nested["msg"] != "token=***" {
		t.Fatalf("nested inline redaction: %v", nested)
	}
}

// wikiObjectList decodes a JSON array response.
func wikiObjectList(t *testing.T, h *aiHarness, path string) []map[string]any {
	t.Helper()
	w := customFieldsRequest(h, h.Token, "GET", path, nil)
	if w.Code != 200 {
		t.Fatalf("GET %s: %d %s", path, w.Code, w.Body.String())
	}
	var out []map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
		t.Fatal(err)
	}
	return out
}
