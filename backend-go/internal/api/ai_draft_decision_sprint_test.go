package api

import (
	"context"
	"encoding/json"
	"net/http"
	"testing"
)

// TestAIDraftDecisionOmitsSprintBrief locks the response contract of the
// decision endpoint: it returns {result, work_item}, and that work item carries
// no sprint brief even when the item sits in a planning sprint. The reference
// endpoint serializes with WorkItemResponse.model_validate and never calls the
// sprint attach helper (work_items/router.py:538), so a brief here would be a
// real parity diff. GET /work-items/{id} still attaches the brief.
func TestAIDraftDecisionOmitsSprintBrief(t *testing.T) {
	settings := openAISettings("", "", "")
	settings.StubResponses = true
	harness := newAIHarness(t, settings)

	// The harness mux only carries the AI routes; the detail endpoint the fixture
	// needs lives on the whole handler.
	harness.Handler = harness.Server.Handler()
	sprintID := harness.seedSprint(t, "Decision Sprint")
	if _, err := harness.Pool.Exec(context.Background(), `INSERT INTO sprint_items
		(id, sprint_id, work_item_id, assignee_id, reviewer_id, created_at, updated_at)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, NULL, NULL, now(), now())`,
		sprintID, harness.ItemID); err != nil {
		t.Fatalf("seed sprint item: %v", err)
	}

	// The sprint brief is visible on the detail endpoint: the fixture is real.
	detail := harness.do(t, http.MethodGet, "/api/v1/work-items/"+harness.ItemID, nil)
	if detail.Code != http.StatusOK {
		t.Fatalf("detail: %d %s", detail.Code, detail.Body.String())
	}
	var detailBody struct {
		Sprint *struct {
			ID string `json:"id"`
		} `json:"sprint"`
	}
	if err := json.Unmarshal(detail.Body.Bytes(), &detailBody); err != nil {
		t.Fatalf("decode detail: %v", err)
	}
	if detailBody.Sprint == nil || detailBody.Sprint.ID != sprintID {
		t.Fatalf("detail must carry the sprint brief, got %s", detail.Body.String())
	}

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
			"operation_id":      "op-ai-sprint",
			"selected_fields":   []string{"title"},
		})
	if decision.Code != http.StatusOK {
		t.Fatalf("decision: %d %s", decision.Code, decision.Body.String())
	}
	var body struct {
		Result map[string]any `json:"result"`
		Item   struct {
			ID     string          `json:"id"`
			Sprint json.RawMessage `json:"sprint"`
		} `json:"work_item"`
	}
	if err := json.Unmarshal(decision.Body.Bytes(), &body); err != nil {
		t.Fatalf("decode decision: %v", err)
	}
	if body.Result["work_item_id"] != harness.ItemID {
		t.Fatalf("result.work_item_id = %v, want %s", body.Result["work_item_id"], harness.ItemID)
	}
	if string(body.Item.Sprint) != "null" {
		t.Fatalf("decision work_item.sprint must be null, got %s", body.Item.Sprint)
	}
}
