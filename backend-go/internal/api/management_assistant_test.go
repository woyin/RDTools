package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/security"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestE17ManagementAssistantPG(t *testing.T) {
	h := testingIsolatedHarness(t)
	ctx := context.Background()
	mux := h.Server.Handler()
	handler := mux

	call := func(token, projectID string, body any) *httptest.ResponseRecorder {
		t.Helper()
		var raw []byte
		if body != nil {
			var err error
			raw, err = json.Marshal(body)
			if err != nil {
				t.Fatal(err)
			}
		}
		r := httptest.NewRequest(http.MethodPost,
			"/api/v1/ai-governance/projects/"+projectID+"/management-assistant", strings.NewReader(string(raw)))
		r.Header.Set("Content-Type", "application/json")
		if token != "" {
			r.Header.Set("Authorization", "Bearer "+token)
		}
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}

	now := time.Now().UTC()
	insertItem := func(projectID, title, status string, owner any, created, updated time.Time) string {
		t.Helper()
		var id string
		if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items
			(id, title, type, status, priority, clarification_questions, project_id, reporter_id, owner_id, created_at, updated_at)
			VALUES (gen_random_uuid(), $1, 'task', $2, 'high', '[]'::json, $3::uuid, $4::uuid, $5::uuid, $6, $7)
			RETURNING id::text`, title, status, projectID, h.UserID, owner, created, updated).Scan(&id); err != nil {
			t.Fatalf("seed item %s: %v", title, err)
		}
		return id
	}

	var otherProjectID, emptyProjectID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO projects (id, name, key, status, owner_id)
		VALUES (gen_random_uuid(), 'E17 other', $1, 'active', $2::uuid) RETURNING id::text`,
		"E17O"+strings.ToUpper(harnessSuffix(t)[:4]), h.UserID).Scan(&otherProjectID); err != nil {
		t.Fatalf("seed other project: %v", err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO projects (id, name, key, status, owner_id)
		VALUES (gen_random_uuid(), 'E17 empty', $1, 'active', $2::uuid) RETURNING id::text`,
		"E17E"+strings.ToUpper(harnessSuffix(t)[:4]), h.UserID).Scan(&emptyProjectID); err != nil {
		t.Fatalf("seed empty project: %v", err)
	}
	t.Cleanup(func() {
		cleanup := context.Background()
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM pr_review_metrics WHERE project_id IN ($1::uuid, $2::uuid, $3::uuid)`, h.ProjectID, otherProjectID, emptyProjectID)
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM work_item_spec_gates WHERE project_id IN ($1::uuid, $2::uuid, $3::uuid)`, h.ProjectID, otherProjectID, emptyProjectID)
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM work_items WHERE project_id IN ($1::uuid, $2::uuid)`, otherProjectID, emptyProjectID)
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM projects WHERE id IN ($1::uuid, $2::uuid)`, otherProjectID, emptyProjectID)
	})

	// Secret visible item title that must never reach the upstream provider.
	secretVisibleID := insertItem(h.ProjectID, "E17机密事项标题", "in_progress", h.UserID, now.Add(-4*24*time.Hour), now.Add(-4*24*time.Hour))
	insertItem(otherProjectID, "E17跨项目秘密事项", "done", nil, now.Add(-2*24*time.Hour), now.Add(-1*time.Hour))
	_ = secretVisibleID

	// Six completed visible items in the 30-day window: enough for a forecast.
	for i := 0; i < 6; i++ {
		insertItem(h.ProjectID, "E17已完成事项", "done", h.UserID,
			now.Add(-time.Duration(5+i)*24*time.Hour), now.Add(-time.Duration(1+i)*time.Hour))
	}
	// Five active items assigned to the owner (over the resource threshold) and one waiting item.
	for i := 0; i < 5; i++ {
		insertItem(h.ProjectID, "E17活跃事项", "in_progress", h.UserID,
			now.Add(-time.Duration(6+i)*24*time.Hour), now.Add(-time.Duration(2+i)*24*time.Hour))
	}
	// Existing harness item is unassigned active backlog.

	if _, err := h.Pool.Exec(ctx, `INSERT INTO work_item_spec_gates (work_item_id, project_id, ai_involvement)
		VALUES ($1::uuid, $2::uuid, 'assisted')
		ON CONFLICT (work_item_id) DO UPDATE SET ai_involvement='assisted'`, h.ItemID, h.ProjectID); err != nil {
		t.Fatalf("seed spec gate: %v", err)
	}
	mergedAI := now.Add(-8 * time.Hour)
	mergedNon := now.Add(-4 * time.Hour)
	if _, err := h.Pool.Exec(ctx, `INSERT INTO pr_review_metrics
		(id, project_id, work_item_id, repository_name, pr_number, state, opened_at, merged_at,
		 lines_changed, rework_lines_14d, ai_assisted)
		VALUES
		(gen_random_uuid(), $1::uuid, $2::uuid, 'e17-repo', 101, 'merged', $3, $4, 100, 0, true),
		(gen_random_uuid(), $1::uuid, $2::uuid, 'e17-repo', 102, 'merged', $5, $6, 100, 20, false)`,
		h.ProjectID, h.ItemID, now.Add(-10*time.Hour), mergedAI, now.Add(-10*time.Hour), mergedNon); err != nil {
		t.Fatalf("seed pr metrics: %v", err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO ai_usage_records
		(id, call_id, project_id, task_type, provider, model, total_tokens, cost_usd, work_item_id)
		VALUES (gen_random_uuid(), gen_random_uuid()::text, $1::uuid, 'draft', 'test', 'test-model', 100, 1.5, $2::uuid)`,
		h.ProjectID, h.ItemID); err != nil {
		t.Fatalf("seed ai usage: %v", err)
	}

	w := call(h.Token, h.ProjectID, map[string]any{
		"question": "请说明项目健康度、交付预测、资源瓶颈和 AI 效能",
		"use_ai":   false,
	})
	if w.Code != http.StatusOK {
		t.Fatalf("management assistant: %d %s", w.Code, w.Body.String())
	}
	var result store.ManagementAssistantResult
	if err := json.Unmarshal(w.Body.Bytes(), &result); err != nil {
		t.Fatalf("decode result: %v body=%s", err, w.Body.String())
	}
	if result.ProjectID != h.ProjectID || !result.ReadOnly || result.AutoActionsExecuted {
		t.Fatalf("unexpected envelope: %+v", result)
	}
	if result.GeneratedAt.IsZero() || result.TimeWindow.Days != 30 {
		t.Fatalf("missing time window: %+v", result.TimeWindow)
	}
	if result.Health.WaitingItems < 1 || result.Health.BacklogItems < 1 || result.Health.Thresholds.WaitingWarnDays == 0 {
		t.Fatalf("unexpected health: %+v", result.Health)
	}
	if result.DeliveryForecast.SampleSize != 6 || result.DeliveryForecast.MinimumDoneSamples == 0 {
		t.Fatalf("unexpected delivery samples: %+v", result.DeliveryForecast)
	}
	if result.DeliveryForecast.Status != "ok" || result.DeliveryForecast.EstimatedDays == nil {
		t.Fatalf("expected forecast with enough samples: %+v", result.DeliveryForecast)
	}
	if result.ResourceBottlenecks.OverloadedOwnerCount < 1 || result.ResourceBottlenecks.MaxOwnerActiveItems < 5 {
		t.Fatalf("expected resource bottleneck: %+v", result.ResourceBottlenecks)
	}
	if result.AIEfficacy.CausalClaimAllowed || result.AIEfficacy.AIAssisted.PRSampleSize < 1 {
		t.Fatalf("unexpected ai efficacy: %+v", result.AIEfficacy)
	}
	if len(result.Evidence) == 0 || len(result.Limitations) == 0 || len(result.Thresholds) == 0 || len(result.Samples) == 0 {
		t.Fatalf("missing traceability fields: evidence=%d limitations=%d thresholds=%v samples=%v",
			len(result.Evidence), len(result.Limitations), result.Thresholds, result.Samples)
	}
	for _, keyword := range []string{"健康度", "交付预测", "资源瓶颈", "AI 效能", "局限"} {
		if !strings.Contains(result.Answer, keyword) {
			t.Fatalf("answer missing %q: %s", keyword, result.Answer)
		}
	}
	body := w.Body.String()
	for _, forbidden := range []string{"E17跨项目秘密事项", otherProjectID} {
		if strings.Contains(body, forbidden) {
			t.Fatalf("response leaked cross-project data %q", forbidden)
		}
	}

	// Empty project: not enough throughput samples; no fabricated forecast.
	empty := call(h.Token, emptyProjectID, map[string]any{"question": "什么时候能交付？"})
	if empty.Code != http.StatusOK {
		t.Fatalf("empty project: %d %s", empty.Code, empty.Body.String())
	}
	var emptyResult store.ManagementAssistantResult
	if err := json.Unmarshal(empty.Body.Bytes(), &emptyResult); err != nil {
		t.Fatal(err)
	}
	if emptyResult.DeliveryForecast.Status != "insufficient_samples" ||
		emptyResult.DeliveryForecast.EstimatedDays != nil ||
		emptyResult.DeliveryForecast.EstimatedCompletionDate != nil {
		t.Fatalf("insufficient samples must not forecast: %+v", emptyResult.DeliveryForecast)
	}
	if !strings.Contains(emptyResult.Answer, "样本不足") {
		t.Fatalf("answer must disclose insufficient samples: %s", emptyResult.Answer)
	}

	// Validation, authentication and authorization.
	if got := call(h.Token, h.ProjectID, map[string]any{"question": "   "}); got.Code != http.StatusUnprocessableEntity {
		t.Fatalf("empty question: %d %s", got.Code, got.Body.String())
	}
	if got := call(h.Token, "not-a-uuid", map[string]any{"question": "健康度"}); got.Code != http.StatusUnprocessableEntity {
		t.Fatalf("invalid project id: %d %s", got.Code, got.Body.String())
	}
	if got := call("", h.ProjectID, map[string]any{"question": "健康度"}); got.Code != http.StatusUnauthorized {
		t.Fatalf("unauthenticated: %d %s", got.Code, got.Body.String())
	}
	var outsiderID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users (id, username, email, is_active, role)
		VALUES (gen_random_uuid(), $1, $2, true, 'member') RETURNING id::text`,
		"e17-out-"+harnessSuffix(t), "e17-out-"+harnessSuffix(t)+"@example.test").Scan(&outsiderID); err != nil {
		t.Fatalf("seed outsider: %v", err)
	}
	t.Cleanup(func() {
		_, _ = h.Pool.Exec(context.Background(), `DELETE FROM users WHERE id=$1::uuid`, outsiderID)
	})
	outsiderToken, err := security.IssueToken("ai-draft-test-secret", outsiderID, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	if got := call(outsiderToken, h.ProjectID, map[string]any{"question": "健康度"}); got.Code != http.StatusForbidden {
		t.Fatalf("non-member: %d %s", got.Code, got.Body.String())
	}

	// Explicit use_ai=true calls the configured local provider with aggregates only.
	var mu sync.Mutex
	providerCalls := 0
	var providerBody string
	provider := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		providerCalls++
		var decoded map[string]any
		_ = json.NewDecoder(r.Body).Decode(&decoded)
		raw, _ := json.Marshal(decoded)
		providerBody = string(raw)
		mu.Unlock()
		writeJSON(w, 200, map[string]any{
			"choices": []any{map[string]any{"finish_reason": "stop", "message": map[string]any{"content": "根据脱敏聚合指标：项目需关注等待事项与资源集中。"}}},
			"usage":   map[string]any{"prompt_tokens": 100, "completion_tokens": 30, "total_tokens": 130},
		})
	}))
	defer provider.Close()
	h.Server.cfg.AI = openAISettings("test-key", "test-model", provider.URL)
	h.setSettings(t, `{"enabled_features":{"assistant":true},"monthly_token_budget":100000}`)
	aiResp := call(h.Token, h.ProjectID, map[string]any{
		"question": "请说明项目健康度、交付预测、资源瓶颈和 AI 效能",
		"use_ai":   true,
	})
	if aiResp.Code != http.StatusOK {
		t.Fatalf("use_ai: %d %s", aiResp.Code, aiResp.Body.String())
	}
	var aiResult store.ManagementAssistantResult
	if err := json.Unmarshal(aiResp.Body.Bytes(), &aiResult); err != nil {
		t.Fatal(err)
	}
	if aiResult.AI == nil || !aiResult.AI.Used || aiResult.AI.Content == "" || aiResult.AI.FeatureID != "assistant" {
		t.Fatalf("missing ai metadata: %+v", aiResult.AI)
	}
	if !strings.Contains(aiResult.Answer, "AI 解读") {
		t.Fatalf("ai answer not included: %s", aiResult.Answer)
	}
	mu.Lock()
	calls, sent := providerCalls, providerBody
	mu.Unlock()
	if calls != 1 {
		t.Fatalf("expected one provider call, got %d", calls)
	}
	for _, forbidden := range []string{"E17机密事项标题", "E17跨项目秘密事项", otherProjectID, h.ProjectID, h.UserID, secretVisibleID} {
		if strings.Contains(sent, forbidden) {
			t.Fatalf("provider payload leaked raw data %q: %s", forbidden, sent)
		}
	}
	if !strings.Contains(sent, "daily_throughput") && !strings.Contains(sent, "delivery_forecast") {
		t.Fatalf("provider payload missing aggregate metrics: %s", sent)
	}
	var usageCount, settledReservations int
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM ai_usage_records WHERE project_id=$1::uuid AND task_type='management_assistant' AND feature_id='assistant'`, h.ProjectID).Scan(&usageCount); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM ai_budget_reservations WHERE project_id=$1::uuid AND status='settled'`, h.ProjectID).Scan(&settledReservations); err != nil {
		t.Fatal(err)
	}
	if usageCount != 1 || settledReservations < 1 {
		t.Fatalf("expected usage and settled budget reservation, got usage=%d reservations=%d", usageCount, settledReservations)
	}

	// Feature switch blocks the AI call with a clear failure and no new provider call.
	h.setSettings(t, `{"enabled_features":{"assistant":false}}`)
	disabled := call(h.Token, h.ProjectID, map[string]any{"question": "AI 效能", "use_ai": true})
	if disabled.Code != http.StatusForbidden || !strings.Contains(disabled.Body.String(), "ai_feature_disabled") {
		t.Fatalf("feature disabled: %d %s", disabled.Code, disabled.Body.String())
	}
	mu.Lock()
	if providerCalls != 1 {
		t.Fatalf("disabled feature must not call provider, calls=%d", providerCalls)
	}
	mu.Unlock()

	// Unconfigured provider is an explicit 503 failure.
	h.setSettings(t, `{"enabled_features":{"assistant":true}}`)
	h.Server.cfg.AI = openAISettings("", "", "")
	unconfigured := call(h.Token, h.ProjectID, map[string]any{"question": "AI 效能", "use_ai": true})
	if unconfigured.Code != http.StatusServiceUnavailable || !strings.Contains(unconfigured.Body.String(), "ai_not_configured") {
		t.Fatalf("unconfigured: %d %s", unconfigured.Code, unconfigured.Body.String())
	}
}
