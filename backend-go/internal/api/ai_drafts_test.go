package api

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/woyin/RDTools/backend-go/internal/config"
	"github.com/woyin/RDTools/backend-go/internal/security"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// aiHarness is one isolated project with an owner, a work item and an
// authenticated server. Every test seeds its own rows and removes them again.
// The tests need RDTOOLS_TEST_DATABASE_URL because the budget reservation, the
// draft row and the usage row only exist on the real schema.
type aiHarness struct {
	Server    *Server
	Handler   http.Handler
	Pool      *pgxpool.Pool
	Token     string
	UserID    string
	ProjectID string
	ItemID    string
	ItemTitle string
}

func newAIHarness(t *testing.T, settings config.AISettings) *aiHarness {
	t.Helper()
	databaseURL := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if databaseURL == "" {
		t.Skip("set RDTOOLS_TEST_DATABASE_URL to run the AI draft API tests")
	}
	ctx := context.Background()
	pool, err := pgxpool.New(ctx, databaseURL)
	if err != nil {
		t.Fatalf("open pool: %v", err)
	}
	harness := &aiHarness{Pool: pool}
	suffix := harnessSuffix(t)
	if err := pool.QueryRow(ctx, `INSERT INTO users (id, username, email, is_active, role)
		VALUES (gen_random_uuid(), $1, $2, true, 'member') RETURNING id::text`,
		"aid-"+suffix, "aid-"+suffix+"@example.test").Scan(&harness.UserID); err != nil {
		t.Fatalf("seed user: %v", err)
	}
	if err := pool.QueryRow(ctx, `INSERT INTO projects (id, name, key, status, owner_id)
		VALUES (gen_random_uuid(), $1, $2, 'active', $3::uuid) RETURNING id::text`,
		"AID "+suffix, "AI"+strings.ToUpper(suffix[:5]), harness.UserID).Scan(&harness.ProjectID); err != nil {
		t.Fatalf("seed project: %v", err)
	}
	if _, err := pool.Exec(ctx, `INSERT INTO project_members (id, project_id, user_id, role)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'owner')`, harness.ProjectID, harness.UserID); err != nil {
		t.Fatalf("seed membership: %v", err)
	}
	harness.ItemTitle = "AI 草稿事项 " + suffix
	if err := pool.QueryRow(ctx, `INSERT INTO work_items
		(id, title, description, type, status, priority, clarification_questions, project_id, reporter_id)
		VALUES (gen_random_uuid(), $1, $2, 'feature', 'needs_triage', 'high', '[]'::json, $3::uuid, $4::uuid)
		RETURNING id::text`,
		harness.ItemTitle, "原始描述", harness.ProjectID, harness.UserID).Scan(&harness.ItemID); err != nil {
		t.Fatalf("seed work item: %v", err)
	}

	cfg := config.Config{
		DatabaseURL: databaseURL,
		Environment: "test",
		JWTSecret:   "ai-draft-test-secret",
		AI:          settings,
	}
	db, err := store.Open(ctx, databaseURL)
	if err != nil {
		t.Fatalf("open store: %v", err)
	}
	harness.Server = New(cfg, db)
	mux := http.NewServeMux()
	harness.Server.RegisterAIDraftRoutes(mux)
	harness.Server.RegisterScheduleRoutes(mux)
	harness.Handler = mux
	token, err := security.IssueToken(cfg.JWTSecret, harness.UserID, 0, 60)
	if err != nil {
		t.Fatalf("issue token: %v", err)
	}
	harness.Token = token

	t.Cleanup(func() {
		cleanup := context.Background()
		// Dependency order matters: children before parents, and every audit
		// row this harness wrote is removed by its actor.
		for _, statement := range []string{
			`DELETE FROM email_outbox WHERE notification_id IN(SELECT id FROM notifications WHERE project_id=$1::uuid)`,
			`DELETE FROM notifications WHERE project_id=$1::uuid`,
			`DELETE FROM activity_logs WHERE project_id=$1::uuid`,
			`DELETE FROM watches WHERE entity_type='work_item' AND entity_id IN(SELECT id FROM work_items WHERE project_id=$1::uuid)`,
			`DELETE FROM ai_usage_records WHERE project_id = $1::uuid`,
			`DELETE FROM ai_draft_adoptions WHERE draft_id IN
				(SELECT id FROM ai_drafts WHERE project_id = $1::uuid)`,
			`DELETE FROM ai_drafts WHERE project_id = $1::uuid`,
			`DELETE FROM ai_decision_events WHERE project_id = $1::uuid`,
			`DELETE FROM ai_budget_reservations WHERE project_id = $1::uuid`,
			`DELETE FROM ai_schedule_adoptions WHERE suggestion_id IN
				(SELECT id FROM ai_schedule_suggestions WHERE project_id = $1::uuid)`,
			`DELETE FROM ai_schedule_suggestions WHERE project_id = $1::uuid`,
			`DELETE FROM sprint_items WHERE sprint_id IN
				(SELECT id FROM sprints WHERE project_id = $1::uuid)`,
			`DELETE FROM sprints WHERE project_id = $1::uuid`,
			`DELETE FROM work_items WHERE project_id = $1::uuid`,
			`DELETE FROM project_members WHERE project_id = $1::uuid`,
			`DELETE FROM projects WHERE id = $1::uuid`,
		} {
			if _, err := pool.Exec(cleanup, statement, harness.ProjectID); err != nil {
				t.Errorf("cleanup %q: %v", statement, err)
			}
		}
		if _, err := pool.Exec(cleanup, `DELETE FROM audit_logs WHERE user_id = $1::uuid`, harness.UserID); err != nil {
			t.Errorf("cleanup audit: %v", err)
		}
		if _, err := pool.Exec(cleanup, `DELETE FROM users WHERE id = $1::uuid`, harness.UserID); err != nil {
			t.Errorf("cleanup user: %v", err)
		}
		db.Close()
		pool.Close()
	})
	return harness
}

// harnessSuffix returns a random hex suffix for unique fixture names.
func harnessSuffix(t *testing.T) string {
	t.Helper()
	buffer := make([]byte, 6)
	if _, err := rand.Read(buffer); err != nil {
		t.Fatalf("random suffix: %v", err)
	}
	return hex.EncodeToString(buffer)
}

func (h *aiHarness) do(t *testing.T, method, path string, body any) *httptest.ResponseRecorder {
	t.Helper()
	var payload []byte
	if body != nil {
		encoded, err := json.Marshal(body)
		if err != nil {
			t.Fatalf("encode body: %v", err)
		}
		payload = encoded
	}
	request := httptest.NewRequest(method, path+"?token="+h.Token, bytes.NewReader(payload))
	request.Header.Set("Content-Type", "application/json")
	recorder := httptest.NewRecorder()
	h.Handler.ServeHTTP(recorder, request)
	return recorder
}

func (h *aiHarness) count(t *testing.T, table, where string, args ...any) int {
	t.Helper()
	var total int
	if err := h.Pool.QueryRow(context.Background(),
		"SELECT count(*) FROM "+table+" WHERE "+where, args...).Scan(&total); err != nil {
		t.Fatalf("count %s: %v", table, err)
	}
	return total
}

func (h *aiHarness) setSettings(t *testing.T, settings string) {
	t.Helper()
	if _, err := h.Pool.Exec(context.Background(),
		`UPDATE projects SET ai_settings = $2::json WHERE id = $1::uuid`, h.ProjectID, settings); err != nil {
		t.Fatalf("set ai_settings: %v", err)
	}
}

func openAISettings(apiKey, model, apiBase string) config.AISettings {
	return config.AISettings{
		DefaultProvider:     "openai",
		DraftTimeoutSeconds: 30,
		Providers: map[string]config.AIProviderSettings{
			"openai": {APIKey: apiKey, Model: model, APIBase: apiBase},
		},
	}
}

// TestAIGenerationNotConfigured proves a missing key/model is a 503 that
// writes nothing: not a 501, and no draft, usage or reservation row.
func TestAIGenerationNotConfigured(t *testing.T) {
	harness := newAIHarness(t, openAISettings("", "", ""))
	response := harness.do(t, http.MethodPost,
		"/api/v1/work-items/"+harness.ItemID+"/ai/refinement-drafts", nil)
	if response.Code != http.StatusServiceUnavailable {
		t.Fatalf("expected 503, got %d: %s", response.Code, response.Body.String())
	}
	var body map[string]any
	if err := json.Unmarshal(response.Body.Bytes(), &body); err != nil {
		t.Fatalf("decode body: %v", err)
	}
	if body["code"] != "ai_not_configured" {
		t.Fatalf("expected the ai_not_configured code, got %v", body)
	}
	if got := harness.count(t, "ai_drafts", "project_id = $1::uuid", harness.ProjectID); got != 0 {
		t.Fatalf("expected no draft rows, got %d", got)
	}
	if got := harness.count(t, "ai_usage_records", "project_id = $1::uuid", harness.ProjectID); got != 0 {
		t.Fatalf("expected no usage rows, got %d", got)
	}
	if got := harness.count(t, "ai_budget_reservations", "project_id = $1::uuid", harness.ProjectID); got != 0 {
		t.Fatalf("expected no reservation rows, got %d", got)
	}
}

// TestAIGenerationRealPath proves the real call chain: a mocked upstream
// returns a reviewable draft, and one draft, one usage row and one settled
// reservation (no open reservation) remain.
func TestAIGenerationRealPath(t *testing.T) {
	answer := map[string]any{
		"suggestions": map[string]any{
			"title": map[string]any{
				"value": "导出报表为 PDF", "certainty": "fact", "reason": "原文提到导出",
			},
		},
		"clarification_questions": []any{},
	}
	answerText, err := json.Marshal(answer)
	if err != nil {
		t.Fatalf("encode answer: %v", err)
	}
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/chat/completions" {
			t.Errorf("unexpected upstream path %s", r.URL.Path)
		}
		envelope := map[string]any{
			"id": "cmpl-ai-draft",
			"choices": []any{map[string]any{
				"finish_reason": "stop",
				"message":       map[string]any{"content": string(answerText)},
			}},
			"usage": map[string]any{"prompt_tokens": 120, "completion_tokens": 40, "total_tokens": 160},
		}
		encoded, encodeErr := json.Marshal(envelope)
		if encodeErr != nil {
			t.Errorf("encode envelope: %v", encodeErr)
		}
		_, _ = w.Write(encoded)
	}))
	defer upstream.Close()

	harness := newAIHarness(t, openAISettings("sk-test", "gpt-4o-mini", upstream.URL))
	harness.setSettings(t, `{"monthly_token_budget": 100000}`)
	response := harness.do(t, http.MethodPost,
		"/api/v1/work-items/"+harness.ItemID+"/ai/refinement-drafts", nil)
	if response.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", response.Code, response.Body.String())
	}
	var draft struct {
		ID             string `json:"id"`
		Kind           string `json:"kind"`
		Revision       int    `json:"revision"`
		Status         string `json:"status"`
		GenerationMode string `json:"generation_mode"`
		Payload        struct {
			Suggestions    map[string]any `json:"suggestions"`
			OriginalValues map[string]any `json:"original_values"`
		}
	}
	if err := json.Unmarshal(response.Body.Bytes(), &draft); err != nil {
		t.Fatalf("decode draft: %v", err)
	}
	if draft.Kind != "requirement_refinement" || draft.Status != "pending" || draft.Revision != 1 {
		t.Fatalf("unexpected draft: %+v", draft)
	}
	if draft.GenerationMode != "llm" {
		t.Fatalf("expected the real generation mode, got %q", draft.GenerationMode)
	}
	if draft.Payload.OriginalValues["title"] == nil {
		t.Fatalf("the draft must carry original_values, got %+v", draft.Payload)
	}
	if got := harness.count(t, "ai_drafts", "project_id = $1::uuid", harness.ProjectID); got != 1 {
		t.Fatalf("expected one draft row, got %d", got)
	}
	if got := harness.count(t, "ai_usage_records", "draft_id = $1::uuid", draft.ID); got != 1 {
		t.Fatalf("expected one usage row, got %d", got)
	}
	if got := harness.count(t, "ai_budget_reservations",
		"project_id = $1::uuid AND status = 'reserved'", harness.ProjectID); got != 0 {
		t.Fatalf("expected no open reservation, got %d", got)
	}
}

// TestAIGenerationBudgetGate proves the Python budget boundary: a taken token
// ceiling and a USD-only ceiling without known pricing both refuse before any
// draft row exists.
func TestAIGenerationBudgetGate(t *testing.T) {
	harness := newAIHarness(t, openAISettings("sk-test", "gpt-4o-mini", "http://127.0.0.1:9/v1"))

	harness.setSettings(t, `{"monthly_token_budget": 1}`)
	response := harness.do(t, http.MethodPost,
		"/api/v1/work-items/"+harness.ItemID+"/ai/refinement-drafts", nil)
	if response.Code != http.StatusTooManyRequests {
		t.Fatalf("expected 429, got %d: %s", response.Code, response.Body.String())
	}
	if !strings.Contains(response.Body.String(), "ai_budget_exceeded") {
		t.Fatalf("expected ai_budget_exceeded, got %s", response.Body.String())
	}
	if got := harness.count(t, "ai_drafts", "project_id = $1::uuid", harness.ProjectID); got != 0 {
		t.Fatalf("a blocked budget must write no draft, got %d", got)
	}

	// USD only, and the model has no price catalogue entry.
	unknown := newAIHarness(t, openAISettings("sk-test", "mystery-model", "http://127.0.0.1:9/v1"))
	unknown.setSettings(t, `{"monthly_budget_usd": 10}`)
	usd := unknown.do(t, http.MethodPost,
		"/api/v1/work-items/"+unknown.ItemID+"/ai/refinement-drafts", nil)
	if usd.Code != http.StatusTooManyRequests {
		t.Fatalf("expected 429, got %d: %s", usd.Code, usd.Body.String())
	}
	if !strings.Contains(usd.Body.String(), "ai_budget_requires_known_pricing") {
		t.Fatalf("expected ai_budget_requires_known_pricing, got %s", usd.Body.String())
	}
	if got := unknown.count(t, "ai_drafts", "project_id = $1::uuid", unknown.ProjectID); got != 0 {
		t.Fatalf("a refused budget must write no draft, got %d", got)
	}
}

// TestAIDraftStubGenerate proves the frozen stub shape and that it reserves no
// budget and writes no usage row.
func TestAIDraftStubGenerate(t *testing.T) {
	settings := openAISettings("", "", "")
	settings.StubResponses = true
	harness := newAIHarness(t, settings)
	response := harness.do(t, http.MethodPost,
		"/api/v1/work-items/"+harness.ItemID+"/ai/refinement-drafts", nil)
	if response.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", response.Code, response.Body.String())
	}
	var draft struct {
		Kind                 string  `json:"kind"`
		PayloadSchemaVersion int     `json:"payload_schema_version"`
		Revision             int     `json:"revision"`
		Status               string  `json:"status"`
		SourceRef            *string `json:"source_ref"`
		SourceRevision       *int    `json:"source_revision"`
		GenerationMode       *string `json:"generation_mode"`
		GenerationModel      *string `json:"generation_model"`
		PromptVersion        string  `json:"prompt_version"`
		Payload              struct {
			Suggestions            map[string]any `json:"suggestions"`
			ClarificationQuestions []any          `json:"clarification_questions"`
			OriginalValues         map[string]any `json:"original_values"`
		}
	}
	if err := json.Unmarshal(response.Body.Bytes(), &draft); err != nil {
		t.Fatalf("decode draft: %v", err)
	}
	if draft.Kind != "requirement_refinement" || draft.PayloadSchemaVersion != 2 ||
		draft.Revision != 1 || draft.Status != "pending" {
		t.Fatalf("unexpected stub draft: %+v", draft)
	}
	if draft.SourceRef == nil || *draft.SourceRef != "work_item:"+harness.ItemID {
		t.Fatalf("unexpected source ref: %v", draft.SourceRef)
	}
	if draft.SourceRevision == nil || draft.GenerationMode == nil || *draft.GenerationMode != "stub" {
		t.Fatalf("unexpected generation provenance: %+v", draft)
	}
	if draft.GenerationModel == nil || *draft.GenerationModel != "stub" || draft.PromptVersion != "stub" {
		t.Fatalf("unexpected stub model/prompt: %+v", draft)
	}
	if len(draft.Payload.ClarificationQuestions) != 1 {
		t.Fatalf("expected a single clarification question, got %v", draft.Payload.ClarificationQuestions)
	}
	title, ok := draft.Payload.Suggestions["title"].(map[string]any)
	if !ok || title["certainty"] != "fact" || title["reason"] != "stub" {
		t.Fatalf("unexpected title suggestion: %v", draft.Payload.Suggestions["title"])
	}
	constraints, ok := draft.Payload.Suggestions["execution_constraints"].(map[string]any)
	if !ok || constraints["value"] != "E2E 待确认范围" || constraints["certainty"] != "assumption" {
		t.Fatalf("unexpected constraints suggestion: %v", draft.Payload.Suggestions["execution_constraints"])
	}
	acceptance, _ := draft.Payload.Suggestions["acceptance_criteria"].(map[string]any)
	provenance, _ := acceptance["provenance"].(map[string]any)
	if acceptance["certainty"] != "fact" || provenance["review_status"] != "model_claim" {
		t.Fatalf("expected a factual criterion with model provenance, got %v", acceptance)
	}
	if draft.Payload.OriginalValues["id"] != harness.ItemID {
		t.Fatalf("the stub must carry original_values: %v", draft.Payload.OriginalValues)
	}
	if got := harness.count(t, "ai_usage_records", "project_id = $1::uuid", harness.ProjectID); got != 0 {
		t.Fatalf("the stub writes no usage row, got %d", got)
	}
	if got := harness.count(t, "ai_budget_reservations", "project_id = $1::uuid", harness.ProjectID); got != 0 {
		t.Fatalf("the stub reserves no budget, got %d", got)
	}
}

// TestAIDraftStubRefusesProduction proves a production deployment with the stub
// switch refuses to start.
func TestAIDraftStubRefusesProduction(t *testing.T) {
	t.Setenv("RDTOOLS_DATABASE__URL", "postgresql://user:pass@127.0.0.1:5432/db")
	t.Setenv("RDTOOLS_AUTH__JWT_SECRET", "jwt-secret")
	t.Setenv("RDTOOLS_APP__ENVIRONMENT", "production")
	t.Setenv("RDTOOLS_AI_STUB_RESPONSES", "1")
	if _, err := config.Load(); err == nil || !strings.Contains(err.Error(), "ai.stub_responses") {
		t.Fatalf("expected the ai.stub_responses startup refusal, got %v", err)
	}
}

// TestAIDraftReviewCAS proves the review path is a compare-and-set.
func TestAIDraftReviewCAS(t *testing.T) {
	settings := openAISettings("", "", "")
	settings.StubResponses = true
	harness := newAIHarness(t, settings)
	created := harness.do(t, http.MethodPost,
		"/api/v1/work-items/"+harness.ItemID+"/ai/refinement-drafts", nil)
	if created.Code != http.StatusOK {
		t.Fatalf("create: %d %s", created.Code, created.Body.String())
	}
	var draft struct {
		ID       string `json:"id"`
		Revision int    `json:"revision"`
	}
	if err := json.Unmarshal(created.Body.Bytes(), &draft); err != nil {
		t.Fatalf("decode draft: %v", err)
	}
	reviewPath := "/api/v1/work-items/ai-drafts/" + draft.ID + "/refinement"
	reviewBody := map[string]any{
		"expected_revision": draft.Revision,
		"suggestions": map[string]any{
			"title": map[string]any{
				"value": "审阅后的标题", "certainty": "fact", "reason": "审阅",
			},
		},
		"clarification_questions": []any{},
	}
	first := harness.do(t, http.MethodPut, reviewPath, reviewBody)
	if first.Code != http.StatusOK {
		t.Fatalf("review: %d %s", first.Code, first.Body.String())
	}
	second := harness.do(t, http.MethodPut, reviewPath, reviewBody)
	if second.Code != http.StatusConflict {
		t.Fatalf("expected 409 on a stale review, got %d: %s", second.Code, second.Body.String())
	}
}

// TestAIDraftDecisionPartial proves only the selected fields are written, and
// that the audit, the receipt and the ledger entry are written with it.
func TestAIDraftDecisionPartial(t *testing.T) {
	settings := openAISettings("", "", "")
	settings.StubResponses = true
	harness := newAIHarness(t, settings)
	created := harness.do(t, http.MethodPost,
		"/api/v1/work-items/"+harness.ItemID+"/ai/refinement-drafts", nil)
	if created.Code != http.StatusOK {
		t.Fatalf("create: %d %s", created.Code, created.Body.String())
	}
	var draft struct {
		ID       string `json:"id"`
		Revision int    `json:"revision"`
	}
	if err := json.Unmarshal(created.Body.Bytes(), &draft); err != nil {
		t.Fatalf("decode draft: %v", err)
	}
	decision := harness.do(t, http.MethodPost,
		"/api/v1/work-items/ai-drafts/"+draft.ID+"/refinement/decision",
		map[string]any{
			"decision":          "accept",
			"expected_revision": draft.Revision,
			"operation_id":      "op-ai-partial",
			"note":              "只采纳标题",
			"selected_fields":   []string{"title"},
		})
	if decision.Code != http.StatusOK {
		t.Fatalf("decision: %d %s", decision.Code, decision.Body.String())
	}
	// The reference endpoint answers one envelope: {result, work_item}
	// (work_items/router.py:538). A flat body would break the UI contract.
	var envelope struct {
		Result struct {
			Replayed   bool             `json:"replayed"`
			ReceiptID  string           `json:"receipt_id"`
			Created    []map[string]any `json:"created"`
			WorkItemID string           `json:"work_item_id"`
		} `json:"result"`
		WorkItem *struct {
			ID       string `json:"id"`
			Revision int    `json:"revision"`
		} `json:"work_item"`
	}
	if err := json.Unmarshal(decision.Body.Bytes(), &envelope); err != nil {
		t.Fatalf("decode outcome: %v", err)
	}
	if envelope.WorkItem == nil {
		t.Fatalf("decision must return the work item: %s", decision.Body.String())
	}
	if envelope.Result.WorkItemID != harness.ItemID || envelope.WorkItem.ID != harness.ItemID {
		t.Fatalf("work item mismatch: result=%q body=%q want %q",
			envelope.Result.WorkItemID, envelope.WorkItem.ID, harness.ItemID)
	}
	outcome := envelope.Result
	if outcome.Replayed || len(outcome.Created) != 1 || outcome.ReceiptID == "" {
		t.Fatalf("unexpected decision outcome: %+v", outcome)
	}

	var title, description string
	var revision int
	if err := harness.Pool.QueryRow(context.Background(),
		`SELECT title, COALESCE(description, ''), revision FROM work_items WHERE id = $1::uuid`,
		harness.ItemID).Scan(&title, &description, &revision); err != nil {
		t.Fatalf("read work item: %v", err)
	}
	if title != harness.ItemTitle {
		t.Fatalf("the adopted title must equal the suggestion value, got %q want %q", title, harness.ItemTitle)
	}
	if description != "原始描述" {
		t.Fatalf("an unselected field must keep its value, got %q", description)
	}
	if revision != 2 {
		t.Fatalf("the adoption must bump the work item revision, got %d", revision)
	}

	var changes string
	if err := harness.Pool.QueryRow(context.Background(),
		`SELECT changes FROM audit_logs WHERE action = 'ai_draft.decision' AND entity_id = $1`,
		draft.ID).Scan(&changes); err != nil {
		t.Fatalf("read audit: %v", err)
	}
	var payload map[string]any
	if err := json.Unmarshal([]byte(changes), &payload); err != nil {
		t.Fatalf("decode audit: %v", err)
	}
	selected, ok := payload["selected_fields"].([]any)
	if !ok || len(selected) != 1 || selected[0] != "title" {
		t.Fatalf("unexpected selected_fields: %v", payload["selected_fields"])
	}
	if payload["adopted_fields_count"] != float64(1) || payload["decision"] != "accept" {
		t.Fatalf("unexpected audit extra: %v", payload)
	}
	if got := harness.count(t, "ai_draft_adoptions", "draft_id = $1::uuid", draft.ID); got != 1 {
		t.Fatalf("expected one receipt row, got %d", got)
	}
	if got := harness.count(t, "ai_decision_events", "subject_id = $1::uuid", draft.ID); got != 1 {
		t.Fatalf("expected one ledger entry, got %d", got)
	}

	// The same operation id replays the durable answer.
	replay := harness.do(t, http.MethodPost,
		"/api/v1/work-items/ai-drafts/"+draft.ID+"/refinement/decision",
		map[string]any{
			"decision":          "accept",
			"expected_revision": draft.Revision,
			"operation_id":      "op-ai-partial",
			"note":              "只采纳标题",
			"selected_fields":   []string{"title"},
		})
	if replay.Code != http.StatusOK {
		t.Fatalf("replay: %d %s", replay.Code, replay.Body.String())
	}
	var replayed struct {
		Result struct {
			Replayed   bool   `json:"replayed"`
			ReceiptID  string `json:"receipt_id"`
			WorkItemID string `json:"work_item_id"`
		} `json:"result"`
		WorkItem *struct {
			ID string `json:"id"`
		} `json:"work_item"`
	}
	if err := json.Unmarshal(replay.Body.Bytes(), &replayed); err != nil {
		t.Fatalf("decode replay: %v", err)
	}
	if replay.Code != http.StatusOK {
		t.Fatalf("a replay must answer 200, got %d", replay.Code)
	}
	if !replayed.Result.Replayed || replayed.Result.ReceiptID != outcome.ReceiptID {
		t.Fatalf("unexpected replay: %+v", replayed)
	}
	if replayed.Result.WorkItemID != harness.ItemID || replayed.WorkItem == nil {
		t.Fatalf("a replay must still return the work item: %s", replay.Body.String())
	}
}
