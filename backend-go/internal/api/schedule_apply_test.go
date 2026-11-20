package api

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

// seedSprint creates one sprint of the harness project and returns its id.
func (h *aiHarness) seedSprint(t *testing.T, name string) string {
	t.Helper()
	var sprintID string
	if err := h.Pool.QueryRow(context.Background(), `INSERT INTO sprints
		(id, project_id, name, goal, status, created_at, updated_at)
		VALUES (gen_random_uuid(), $1::uuid, $2, NULL, 'planning', now(), now())
		RETURNING id::text`, h.ProjectID, name).Scan(&sprintID); err != nil {
		t.Fatalf("seed sprint: %v", err)
	}
	// The harness cleanup removes the sprints of this project in dependency
	// order, so no per-sprint cleanup is needed here.
	return sprintID
}

// TestSuggestScheduleNotConfigured proves an unconfigured provider is a 503
// and stores no suggestion row.
func TestSuggestScheduleNotConfigured(t *testing.T) {
	harness := newAIHarness(t, openAISettings("", "", ""))
	response := harness.do(t, http.MethodPost, "/api/v1/ai/suggest-schedule", map[string]any{
		"project_id": harness.ProjectID,
	})
	if response.Code != http.StatusServiceUnavailable {
		t.Fatalf("expected 503, got %d: %s", response.Code, response.Body.String())
	}
	if !strings.Contains(response.Body.String(), "ai_not_configured") {
		t.Fatalf("expected ai_not_configured, got %s", response.Body.String())
	}
	if got := harness.count(t, "ai_schedule_suggestions", "project_id = $1::uuid", harness.ProjectID); got != 0 {
		t.Fatalf("expected no suggestion rows, got %d", got)
	}
}

// TestSuggestScheduleRealPath proves the real call chain stores one reviewable
// suggestion with its candidate versions.
func TestSuggestScheduleRealPath(t *testing.T) {
	var harness *aiHarness
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		answer, err := json.Marshal(map[string]any{
			"assignments": []any{map[string]any{
				"item_id": harness.ItemID, "assignee_id": nil, "reason": "容量允许",
			}},
			"warnings":         []any{},
			"needs_correction": false,
		})
		if err != nil {
			t.Errorf("encode answer: %v", err)
		}
		envelope, err := json.Marshal(map[string]any{
			"id": "cmpl-schedule",
			"choices": []any{map[string]any{
				"finish_reason": "stop",
				"message":       map[string]any{"content": string(answer)},
			}},
			"usage": map[string]any{"prompt_tokens": 200, "completion_tokens": 50, "total_tokens": 250},
		})
		if err != nil {
			t.Errorf("encode envelope: %v", err)
		}
		_, _ = w.Write(envelope)
	}))
	defer upstream.Close()

	harness = newAIHarness(t, openAISettings("sk-test", "gpt-4o-mini", upstream.URL))
	sprintID := harness.seedSprint(t, "Schedule Sprint")
	response := harness.do(t, http.MethodPost, "/api/v1/ai/suggest-schedule", map[string]any{
		"project_id": harness.ProjectID,
		"sprint_id":  sprintID,
	})
	if response.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", response.Code, response.Body.String())
	}
	var answer struct {
		SuggestionID string          `json:"suggestion_id"`
		Suggestion   json.RawMessage `json:"suggestion"`
	}
	if err := json.Unmarshal(response.Body.Bytes(), &answer); err != nil {
		t.Fatalf("decode suggestion: %v", err)
	}
	if answer.SuggestionID == "" {
		t.Fatalf("the answer must carry suggestion_id, got %s", response.Body.String())
	}
	var plan map[string]any
	if err := json.Unmarshal(answer.Suggestion, &plan); err != nil {
		t.Fatalf("decode plan: %v", err)
	}
	assignments, ok := plan["assignments"].([]any)
	if !ok || len(assignments) != 1 {
		t.Fatalf("the answer must carry the verified plan, got %v", plan)
	}
	entry := assignments[0].(map[string]any)
	if entry["item_id"] != harness.ItemID || entry["title"] == nil || entry["item_type"] == nil {
		t.Fatalf("the verified entry must carry the candidate facts, got %v", entry)
	}
	validation, ok := plan["planning_validation"].(map[string]any)
	if !ok || validation["planned_story_points"] == nil {
		t.Fatalf("planning_validation must be computed, got %v", plan["planning_validation"])
	}

	// The stored row keeps the candidate versions for drift detection.
	stored := harness.do(t, http.MethodGet,
		"/api/v1/sprints/"+sprintID+"/schedule-suggestions/"+answer.SuggestionID, nil)
	if stored.Code != http.StatusOK {
		t.Fatalf("read: %d %s", stored.Code, stored.Body.String())
	}
	var row struct {
		Suggestion struct {
			Plan              map[string]any `json:"plan"`
			CandidateVersions map[string]any `json:"candidate_versions"`
			Generation        map[string]any `json:"generation"`
		} `json:"suggestion"`
	}
	if err := json.Unmarshal(stored.Body.Bytes(), &row); err != nil {
		t.Fatalf("decode stored row: %v", err)
	}
	if row.Suggestion.CandidateVersions[harness.ItemID] == nil {
		t.Fatalf("the row must keep candidate versions, got %v", row.Suggestion.CandidateVersions)
	}
	if row.Suggestion.Generation["mode"] != "llm" {
		t.Fatalf("expected the real generation marker, got %v", row.Suggestion.Generation)
	}
	if got := harness.count(t, "ai_schedule_suggestions", "project_id = $1::uuid", harness.ProjectID); got != 1 {
		t.Fatalf("expected one suggestion row, got %d", got)
	}
	if got := harness.count(t, "ai_usage_records", "project_id = $1::uuid", harness.ProjectID); got != 1 {
		t.Fatalf("expected one usage row, got %d", got)
	}
}

// TestScheduleSuggestionRead proves the read endpoint and its sprint guard.
func TestScheduleSuggestionRead(t *testing.T) {
	settings := openAISettings("", "", "")
	settings.StubResponses = true
	harness := newAIHarness(t, settings)
	sprintID := harness.seedSprint(t, "Read Sprint")
	otherSprintID := harness.seedSprint(t, "Other Sprint")

	created := harness.do(t, http.MethodPost, "/api/v1/ai/suggest-schedule", map[string]any{
		"project_id": harness.ProjectID,
		"sprint_id":  sprintID,
	})
	if created.Code != http.StatusOK {
		t.Fatalf("create: %d %s", created.Code, created.Body.String())
	}
	var createdAnswer struct {
		SuggestionID string `json:"suggestion_id"`
	}
	if err := json.Unmarshal(created.Body.Bytes(), &createdAnswer); err != nil {
		t.Fatalf("decode suggestion: %v", err)
	}
	read := harness.do(t, http.MethodGet,
		"/api/v1/sprints/"+sprintID+"/schedule-suggestions/"+createdAnswer.SuggestionID, nil)
	if read.Code != http.StatusOK {
		t.Fatalf("read: %d %s", read.Code, read.Body.String())
	}
	var row struct {
		ID         string  `json:"id"`
		ProjectID  string  `json:"project_id"`
		SprintID   *string `json:"sprint_id"`
		CreatedAt  *string `json:"created_at"`
		Suggestion struct {
			Generation map[string]any `json:"generation"`
		}
	}
	if err := json.Unmarshal(read.Body.Bytes(), &row); err != nil {
		t.Fatalf("decode read: %v", err)
	}
	if row.ID != createdAnswer.SuggestionID || row.ProjectID != harness.ProjectID || row.SprintID == nil {
		t.Fatalf("unexpected read row: %+v", row)
	}
	if row.CreatedAt == nil {
		t.Fatal("the read response must carry created_at")
	}
	if row.Suggestion.Generation["mode"] != "stub" {
		t.Fatalf("expected the stub marker, got %v", row.Suggestion.Generation)
	}

	wrongSprint := harness.do(t, http.MethodGet,
		"/api/v1/sprints/"+otherSprintID+"/schedule-suggestions/"+createdAnswer.SuggestionID, nil)
	if wrongSprint.Code != http.StatusNotFound {
		t.Fatalf("expected 404 for another sprint, got %d: %s", wrongSprint.Code, wrongSprint.Body.String())
	}
}

// TestApplyScheduleSuggestionAPI proves the apply handler writes the items, the
// receipt and replays the same operation id.
func TestApplyScheduleSuggestionAPI(t *testing.T) {
	settings := openAISettings("", "", "")
	settings.StubResponses = true
	harness := newAIHarness(t, settings)
	sprintID := harness.seedSprint(t, "Apply Sprint")
	created := harness.do(t, http.MethodPost, "/api/v1/ai/suggest-schedule", map[string]any{
		"project_id": harness.ProjectID,
		"sprint_id":  sprintID,
	})
	if created.Code != http.StatusOK {
		t.Fatalf("create: %d %s", created.Code, created.Body.String())
	}
	var createdAnswer struct {
		SuggestionID string `json:"suggestion_id"`
	}
	if err := json.Unmarshal(created.Body.Bytes(), &createdAnswer); err != nil {
		t.Fatalf("decode suggestion: %v", err)
	}
	applyPath := "/api/v1/sprints/" + sprintID + "/schedule-suggestions/" + createdAnswer.SuggestionID + "/apply"
	body := map[string]any{
		"operation_id": "apply-api-1",
		"assignments": []any{map[string]any{
			"item_id": harness.ItemID, "assignee_id": harness.UserID,
		}},
	}
	applied := harness.do(t, http.MethodPost, applyPath, body)
	if applied.Code != http.StatusOK {
		t.Fatalf("apply: %d %s", applied.Code, applied.Body.String())
	}
	var outcome struct {
		Replayed  bool             `json:"replayed"`
		ReceiptID string           `json:"receipt_id"`
		Created   []map[string]any `json:"created"`
	}
	if err := json.Unmarshal(applied.Body.Bytes(), &outcome); err != nil {
		t.Fatalf("decode apply: %v", err)
	}
	if outcome.Replayed || len(outcome.Created) != 1 || outcome.ReceiptID == "" {
		t.Fatalf("unexpected apply outcome: %+v", outcome)
	}
	if got := harness.count(t, "sprint_items", "sprint_id = $1::uuid", sprintID); got != 1 {
		t.Fatalf("expected one sprint item, got %d", got)
	}
	if got := harness.count(t, "ai_schedule_adoptions", "suggestion_id = $1::uuid", createdAnswer.SuggestionID); got != 1 {
		t.Fatalf("expected one receipt row, got %d", got)
	}

	replay := harness.do(t, http.MethodPost, applyPath, body)
	if replay.Code != http.StatusOK {
		t.Fatalf("replay: %d %s", replay.Code, replay.Body.String())
	}
	var replayed struct {
		Replayed  bool             `json:"replayed"`
		ReceiptID string           `json:"receipt_id"`
		Created   []map[string]any `json:"created"`
	}
	if err := json.Unmarshal(replay.Body.Bytes(), &replayed); err != nil {
		t.Fatalf("decode replay: %v", err)
	}
	if !replayed.Replayed || replayed.ReceiptID != outcome.ReceiptID || len(replayed.Created) != 1 {
		t.Fatalf("unexpected replay: %+v", replayed)
	}
	if got := harness.count(t, "sprint_items", "sprint_id = $1::uuid", sprintID); got != 1 {
		t.Fatalf("a replay must not duplicate items, got %d", got)
	}
}

// TestScheduleFeedback proves the schedule feedback value lives on the receipt
// and is overwritten in place.
func TestScheduleFeedback(t *testing.T) {
	settings := openAISettings("", "", "")
	settings.StubResponses = true
	harness := newAIHarness(t, settings)
	sprintID := harness.seedSprint(t, "Feedback Sprint")
	created := harness.do(t, http.MethodPost, "/api/v1/ai/suggest-schedule", map[string]any{
		"project_id": harness.ProjectID,
		"sprint_id":  sprintID,
	})
	if created.Code != http.StatusOK {
		t.Fatalf("create: %d %s", created.Code, created.Body.String())
	}
	var createdAnswer struct {
		SuggestionID string `json:"suggestion_id"`
	}
	if err := json.Unmarshal(created.Body.Bytes(), &createdAnswer); err != nil {
		t.Fatalf("decode suggestion: %v", err)
	}
	basePath := "/api/v1/sprints/" + sprintID + "/schedule-suggestions/" + createdAnswer.SuggestionID
	applied := harness.do(t, http.MethodPost, basePath+"/apply", map[string]any{
		"operation_id": "apply-feedback",
		"assignments": []any{map[string]any{
			"item_id": harness.ItemID, "assignee_id": harness.UserID,
		}},
	})
	if applied.Code != http.StatusOK {
		t.Fatalf("apply: %d %s", applied.Code, applied.Body.String())
	}

	feedbackPath := basePath + "/feedback"
	first := harness.do(t, http.MethodPost, feedbackPath, map[string]any{"usefulness": "useful"})
	if first.Code != http.StatusOK {
		t.Fatalf("first feedback: %d %s", first.Code, first.Body.String())
	}
	second := harness.do(t, http.MethodPost, feedbackPath, map[string]any{
		"usefulness": "not_useful", "reason": "执行者不合适",
	})
	if second.Code != http.StatusOK {
		t.Fatalf("second feedback: %d %s", second.Code, second.Body.String())
	}
	if got := harness.count(t, "ai_schedule_adoptions", "suggestion_id = $1::uuid", createdAnswer.SuggestionID); got != 1 {
		t.Fatalf("feedback must keep one receipt row, got %d", got)
	}
	var stored string
	if err := harness.Pool.QueryRow(context.Background(),
		`SELECT COALESCE(quality_feedback::text, '') FROM ai_schedule_adoptions
		 WHERE suggestion_id = $1::uuid`, createdAnswer.SuggestionID).Scan(&stored); err != nil {
		t.Fatalf("read receipt: %v", err)
	}
	if !strings.Contains(stored, "not_useful") {
		t.Fatalf("the receipt must carry the latest feedback, got %s", stored)
	}
	read := harness.do(t, http.MethodGet, feedbackPath, nil)
	if read.Code != http.StatusOK {
		t.Fatalf("read feedback: %d %s", read.Code, read.Body.String())
	}
	var own struct {
		Usefulness *string `json:"usefulness"`
		Reason     *string `json:"reason"`
	}
	if err := json.Unmarshal(read.Body.Bytes(), &own); err != nil {
		t.Fatalf("decode read: %v", err)
	}
	if own.Usefulness == nil || *own.Usefulness != "not_useful" || own.Reason == nil || *own.Reason != "执行者不合适" {
		t.Fatalf("the author must read their own feedback back, got %+v", own)
	}
}

// TestScheduleGenerationFlagsUnknownItem proves one unverifiable model entry
// becomes needs_correction while the rest of the answer is still reviewable.
func TestScheduleGenerationFlagsUnknownItem(t *testing.T) {
	var harness *aiHarness
	var promptBody string
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, err := io.ReadAll(r.Body)
		if err != nil {
			t.Errorf("read prompt: %v", err)
		}
		promptBody = string(body)
		answer, err := json.Marshal(map[string]any{
			"assignments": []any{
				map[string]any{"item_id": harness.ItemID, "assignee": "不存在的人"},
				map[string]any{"item_id": "00000000-0000-0000-0000-000000000000"},
				map[string]any{"item_id": harness.ItemID},
			},
			"warnings": []any{},
			"risks":    []any{},
		})
		if err != nil {
			t.Errorf("encode answer: %v", err)
		}
		envelope, err := json.Marshal(map[string]any{
			"id": "cmpl-flags",
			"choices": []any{map[string]any{
				"finish_reason": "stop",
				"message":       map[string]any{"content": string(answer)},
			}},
			"usage": map[string]any{"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150},
		})
		if err != nil {
			t.Errorf("encode envelope: %v", err)
		}
		_, _ = w.Write(envelope)
	}))
	defer upstream.Close()

	harness = newAIHarness(t, openAISettings("sk-test", "gpt-4o-mini", upstream.URL))
	response := harness.do(t, http.MethodPost, "/api/v1/ai/suggest-schedule", map[string]any{
		"project_id": harness.ProjectID,
	})
	if response.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", response.Code, response.Body.String())
	}
	var answer struct {
		SuggestionID string `json:"suggestion_id"`
		Suggestion   struct {
			Assignments     []map[string]any `json:"assignments"`
			NeedsCorrection []int            `json:"needs_correction"`
			Warnings        []string         `json:"warnings"`
		} `json:"suggestion"`
	}
	if err := json.Unmarshal(response.Body.Bytes(), &answer); err != nil {
		t.Fatalf("decode answer: %v", err)
	}
	if len(answer.Suggestion.Assignments) != 1 {
		t.Fatalf("only the verifiable entry may survive: %+v", answer.Suggestion.Assignments)
	}
	if answer.Suggestion.Assignments[0]["assignee_id"] != nil {
		t.Fatalf("an unknown executor must be cleared: %+v", answer.Suggestion.Assignments[0])
	}
	if len(answer.Suggestion.NeedsCorrection) != 2 {
		t.Fatalf("expected both bad entries flagged, got %v", answer.Suggestion.NeedsCorrection)
	}
	joined := strings.Join(answer.Suggestion.Warnings, " | ")
	if !strings.Contains(joined, "执行者建议不属于当前项目成员") {
		t.Fatalf("the executor warning is missing: %s", joined)
	}
	// The prompt must carry the reviewed executors and candidates.
	if !strings.Contains(promptBody, "executors") || !strings.Contains(promptBody, harness.ItemID) {
		t.Fatalf("the prompt inputs are incomplete: %s", promptBody[:min(len(promptBody), 400)])
	}
}
