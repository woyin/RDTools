package api

import (
	"context"
	"encoding/json"
	"net/http"
	"strings"
	"testing"
)

// decideStubDraft creates a stub draft and accepts it with the given fields,
// returning the draft id.
func (h *aiHarness) decideStubDraft(t *testing.T, selected []string, note string) string {
	t.Helper()
	created := h.do(t, http.MethodPost,
		"/api/v1/work-items/"+h.ItemID+"/ai/refinement-drafts", nil)
	if created.Code != http.StatusOK {
		t.Fatalf("create stub draft: %d %s", created.Code, created.Body.String())
	}
	var draft struct {
		ID       string `json:"id"`
		Revision int    `json:"revision"`
	}
	if err := json.Unmarshal(created.Body.Bytes(), &draft); err != nil {
		t.Fatalf("decode draft: %v", err)
	}
	decision := h.do(t, http.MethodPost,
		"/api/v1/work-items/ai-drafts/"+draft.ID+"/refinement/decision",
		map[string]any{
			"decision":          "accept",
			"expected_revision": draft.Revision,
			"note":              note,
			"selected_fields":   selected,
		})
	if decision.Code != http.StatusOK {
		t.Fatalf("decide: %d %s", decision.Code, decision.Body.String())
	}
	return draft.ID
}

// TestAIDraftFeedback proves the one feedback value per receipt is overwritten
// in place, the legacy feedback column keeps the decision note, and only the
// decision author reads the reason back.
func TestAIDraftFeedback(t *testing.T) {
	settings := openAISettings("", "", "")
	settings.StubResponses = true
	harness := newAIHarness(t, settings)
	draftID := harness.decideStubDraft(t, []string{"title"}, "只采纳标题")
	feedbackPath := "/api/v1/work-items/ai-drafts/" + draftID + "/adoption-feedback"

	first := harness.do(t, http.MethodPost, feedbackPath, map[string]any{
		"usefulness": "useful",
	})
	if first.Code != http.StatusOK {
		t.Fatalf("first feedback: %d %s", first.Code, first.Body.String())
	}
	reason := "字段划分过粗"
	second := harness.do(t, http.MethodPost, feedbackPath, map[string]any{
		"usefulness": "not_useful",
		"reason":     reason,
	})
	if second.Code != http.StatusOK {
		t.Fatalf("second feedback: %d %s", second.Code, second.Body.String())
	}
	var stored struct {
		Usefulness *string `json:"usefulness"`
		Reason     *string `json:"reason"`
		UpdatedAt  *string `json:"updated_at"`
	}
	if err := json.Unmarshal(second.Body.Bytes(), &stored); err != nil {
		t.Fatalf("decode feedback: %v", err)
	}
	if stored.Usefulness == nil || *stored.Usefulness != "not_useful" {
		t.Fatalf("unexpected usefulness: %+v", stored)
	}
	if stored.Reason == nil || *stored.Reason != reason || stored.UpdatedAt == nil {
		t.Fatalf("unexpected stored feedback: %+v", stored)
	}

	if got := harness.count(t, "ai_draft_adoptions", "draft_id = $1::uuid", draftID); got != 1 {
		t.Fatalf("feedback must keep one receipt row, got %d", got)
	}
	var quality, legacy string
	if err := harness.Pool.QueryRow(context.Background(),
		`SELECT COALESCE(quality_feedback::text, ''), COALESCE(feedback, '')
		 FROM ai_draft_adoptions WHERE draft_id = $1::uuid`, draftID).Scan(&quality, &legacy); err != nil {
		t.Fatalf("read receipt: %v", err)
	}
	if !strings.Contains(quality, "not_useful") {
		t.Fatalf("the receipt must carry the latest feedback, got %s", quality)
	}
	if legacy != "只采纳标题" {
		t.Fatalf("the legacy feedback column must keep the decision note, got %q", legacy)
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
	if own.Usefulness == nil || *own.Usefulness != "not_useful" || own.Reason == nil || *own.Reason != reason {
		t.Fatalf("the author must read their own feedback back, got %+v", own)
	}

	// The audit records the signal, never the reason text.
	var changes string
	if err := harness.Pool.QueryRow(context.Background(),
		`SELECT changes FROM audit_logs
		 WHERE action = 'ai_draft.adoption_feedback' AND entity_id = $1
		 ORDER BY created_at DESC LIMIT 1`,
		draftID).Scan(&changes); err != nil {
		t.Fatalf("read audit: %v", err)
	}
	if strings.Contains(changes, reason) {
		t.Fatalf("the audit must not store the reason text: %s", changes)
	}
	var payload map[string]any
	if err := json.Unmarshal([]byte(changes), &payload); err != nil {
		t.Fatalf("decode audit: %v", err)
	}
	if payload["usefulness"] != "not_useful" || payload["has_reason"] != true {
		t.Fatalf("unexpected audit extra: %v", payload)
	}
	if payload["reason_length"] != float64(len([]rune(reason))) {
		t.Fatalf("unexpected reason length: %v", payload["reason_length"])
	}
}
