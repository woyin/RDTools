package api

import (
	"encoding/json"
	"net/http"
	"strings"
	"unicode/utf8"

	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

func (s *Server) generateWorkItemExtraDraft(kind string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user, ok := s.requireDraftUser(w, r)
		if !ok {
			return
		}
		input, status, ok := workItemExtraDraftInput(w, r, kind)
		if !ok {
			return
		}
		provider := s.cfg.AI.DefaultProvider
		if provider == "" {
			provider = "openai"
		}
		input.Stub = s.cfg.AI.StubResponses
		var generate store.GenerateFunc
		model := "e2e-stub"
		if !input.Stub {
			client, err := ai.NewClient(s.cfg.AI)
			if err != nil {
				s.writeAIError(w, err)
				return
			}
			generate, model = client.ChatCompletion, client.Model()
		}
		drafts, err := s.store.GenerateWorkItemExtraDrafts(r.Context(), principal(user), input, generate, provider, model)
		if err != nil {
			s.writeAIError(w, err)
			return
		}
		if kind != "intake_batch" {
			writeJSON(w, status, toRefinementDraftResponse(drafts[0]))
			return
		}
		result := make([]refinementDraftResponse, 0, len(drafts))
		for _, draft := range drafts {
			result = append(result, toRefinementDraftResponse(draft))
		}
		writeJSON(w, status, result)
	}
}

type intakeDraftAdoptBody struct {
	ExpectedRevision int    `json:"expected_revision"`
	OperationID      string `json:"operation_id"`
}

// adoptWorkItemIntake validates revision and operation identifiers before applying draft adoption as the authenticated actor.
func (s *Server) adoptWorkItemIntake(batch bool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user, ok := s.requireDraftUser(w, r)
		if !ok {
			return
		}
		var requests []store.ExtraDraftDecision
		raw := readBody(r)
		if batch {
			var body struct {
				Items []struct {
					DraftID string `json:"draft_id"`
					intakeDraftAdoptBody
				} `json:"items"`
			}
			if json.Unmarshal(raw, &body) == nil {
				for _, item := range body.Items {
					requests = append(requests, store.ExtraDraftDecision{ID: strings.ToLower(item.DraftID), Input: store.DecisionInput{Decision: "accept", ExpectedRevision: item.ExpectedRevision, OperationID: item.OperationID}})
				}
			}
		} else {
			var body intakeDraftAdoptBody
			if decodeStrict(raw, &body) == nil {
				requests = append(requests, store.ExtraDraftDecision{ID: strings.ToLower(r.PathValue("draft_id")), Input: store.DecisionInput{Decision: "accept", ExpectedRevision: body.ExpectedRevision, OperationID: body.OperationID}})
			}
		}
		if len(requests) < 1 || len(requests) > 50 {
			writeDetail(w, 422, "采纳请求无效", nil)
			return
		}
		seen := map[string]bool{}
		for _, request := range requests {
			if !uuidPattern.MatchString(request.ID) || seen[request.ID] || request.Input.ExpectedRevision < 1 || utf8.RuneCountInString(request.Input.OperationID) > 100 || (batch && request.Input.OperationID == "") {
				writeDetail(w, 422, "采纳请求无效", nil)
				return
			}
			seen[request.ID] = true
		}
		outcomes, err := s.store.DecideWorkItemExtraDrafts(r.Context(), principal(user), "intake", requests)
		if err != nil {
			s.writeAIError(w, err)
			return
		}
		items := make([]workItemResponse, 0, len(outcomes))
		for _, outcome := range outcomes {
			item, err := s.store.WorkItemByID(r.Context(), outcome.WorkItemID)
			if err != nil {
				s.writeAIError(w, err)
				return
			}
			items = append(items, toWorkItemResponse(item))
		}
		if err = s.attachSprints(r.Context(), items); err != nil {
			s.writeAIError(w, err)
			return
		}
		if batch {
			writeJSON(w, 200, items)
		} else {
			writeJSON(w, 200, items[0])
		}
	}
}

// decideWorkItemExtraDraft validates the decision request and submits it with the authenticated actor for authorization and persistence.
func (s *Server) decideWorkItemExtraDraft(kind string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user, ok := s.requireDraftUser(w, r)
		if !ok {
			return
		}
		var body refinementDecisionBody
		id := strings.ToLower(r.PathValue("draft_id"))
		if !uuidPattern.MatchString(id) || decodeStrict(readBody(r), &body) != nil || body.ExpectedRevision < 1 || (body.Decision != "accept" && body.Decision != "reject") || len(body.SelectedFields) > 100 {
			writeDetail(w, 422, "草稿决策请求无效", nil)
			return
		}
		input := store.DecisionInput{Decision: body.Decision, ExpectedRevision: body.ExpectedRevision, Note: body.Note, SelectedFields: body.SelectedFields}
		if body.OperationID != nil {
			input.OperationID = *body.OperationID
		}
		if utf8.RuneCountInString(input.OperationID) > 100 {
			writeDetail(w, 422, "operation_id 超过长度限制", nil)
			return
		}
		outcomes, err := s.store.DecideWorkItemExtraDrafts(r.Context(), principal(user), kind, []store.ExtraDraftDecision{{ID: id, Input: input}})
		if err != nil {
			s.writeAIError(w, err)
			return
		}
		outcome := outcomes[0]
		created := any(outcome.Created)
		ids := make([]string, 0, len(outcome.Created))
		for _, entry := range outcome.Created {
			ids = append(ids, entry["id"].(string))
		}
		if outcome.Replayed {
			created = ids
		}
		result := map[string]any{"replayed": outcome.Replayed, "receipt_id": outcome.ReceiptID, "created": created}
		if kind == "work_item_triage" {
			result["work_item_id"] = outcome.WorkItemID
			ids = []string{outcome.WorkItemID}
		}
		items := make([]workItemResponse, 0, len(ids))
		for _, id := range ids {
			item, err := s.store.WorkItemByID(r.Context(), id)
			if err != nil {
				s.writeAIError(w, err)
				return
			}
			items = append(items, toWorkItemResponse(item))
		}
		if err = s.attachSprints(r.Context(), items); err != nil {
			s.writeAIError(w, err)
			return
		}
		response := map[string]any{"result": result}
		if kind == "work_item_triage" {
			response["work_item"] = items[0]
		} else {
			response["work_items"] = items
		}
		writeJSON(w, 200, response)
	}
}

// workItemExtraDraftInput validates intake source data or work-item generation options according to the draft kind.
func workItemExtraDraftInput(w http.ResponseWriter, r *http.Request, kind string) (store.ExtraDraftGeneration, int, bool) {
	input := store.ExtraDraftGeneration{Kind: kind, ItemID: strings.ToLower(r.PathValue("work_item_id")), Mode: "children"}
	status := http.StatusOK
	switch kind {
	case "intake", "intake_batch":
		var body struct {
			workItemIntakeInput
			SourceItem *string `json:"source_work_item_id"`
		}
		if json.Unmarshal(readBody(r), &body) != nil || body.Project == nil || !uuidPattern.MatchString(*body.Project) || body.Text == nil || *body.Text == "" || (kind == "intake_batch" && utf8.RuneCountInString(*body.Text) > 50000) {
			writeDetail(w, 422, "项目或来源文本无效", nil)
			return input, status, false
		}
		input.Project, input.Text, input.SourceType = strings.ToLower(*body.Project), *body.Text, body.SourceType
		input.URL, input.Reference = body.URL, body.Reference
		if input.SourceType == "" {
			input.SourceType = "pasted_text"
		}
		switch input.SourceType {
		case "manual", "pasted_text", "meeting_note", "chat_excerpt", "git_reference", "external_issue", "customer_feedback":
		default:
			writeDetail(w, 422, "source_type 无效", nil)
			return input, status, false
		}
		if kind == "intake" && body.SourceItem != nil {
			if !uuidPattern.MatchString(*body.SourceItem) {
				writeDetail(w, 422, "来源事项无效", nil)
				return input, status, false
			}
			input.ItemID = strings.ToLower(*body.SourceItem)
		}
		status = http.StatusCreated
	case "work_item_decomposition":
		var body struct {
			Mode string `json:"mode"`
		}
		body.Mode = "children"
		if json.Unmarshal(readBody(r), &body) != nil || (body.Mode != "children" && body.Mode != "acceptance") {
			writeDetail(w, 422, "mode 无效", nil)
			return input, status, false
		}
		input.Mode = body.Mode
	}
	if status == http.StatusOK && !uuidPattern.MatchString(input.ItemID) {
		writeDetail(w, 422, "事项 ID 无效", nil)
		return input, status, false
	}
	return input, status, true
}
