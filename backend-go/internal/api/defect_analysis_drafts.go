package api

import (
	"encoding/json"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"net/http"
)

// defectRootCause routes root-cause draft creation and adoption through the draft workflow after validating scope.
func (s *Server) defectRootCause(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	var body map[string]any
	raw := readBody(r)
	if json.Unmarshal(raw, &body) != nil || body == nil {
		writeFieldErrors(w, fieldError{Type: "dict_type", Loc: []any{"body"}, Msg: "Input should be a valid dictionary", Input: nil})
		return
	}
	draftID := r.PathValue("draft_id")
	if draftID != "" {
		if !uuidPattern.MatchString(draftID) {
			writeFieldErrors(w, uuidField(pathLoc("draft_id"), draftID))
			return
		}
		var input struct {
			DraftID          string `json:"draft_id"`
			ExpectedRevision int    `json:"expected_revision"`
			RootCause        string `json:"root_cause"`
			RemediationPlan  string `json:"remediation_plan"`
		}
		input.ExpectedRevision = 1
		if json.Unmarshal(raw, &input) != nil {
			writeDetail(w, 422, "Invalid request", nil)
			return
		}
		for _, key := range []string{"draft_id", "root_cause"} {
			if _, ok := body[key]; !ok {
				writeFieldErrors(w, missingField("body", key))
				return
			}
		}
		if !uuidPattern.MatchString(input.DraftID) {
			writeFieldErrors(w, uuidField([]any{"body", "draft_id"}, input.DraftID))
			return
		}
		if input.RootCause == "" {
			writeFieldErrors(w, fieldError{Type: "string_too_short", Loc: []any{"body", "root_cause"}, Msg: "String should have at least 1 character", Input: input.RootCause})
			return
		}
		result, err := s.store.DefectRootCauseAdopt(r.Context(), principal(user), draftID, input.ExpectedRevision, input.RootCause, input.RemediationPlan)
		if err != nil {
			s.writeAIError(w, err)
			return
		}
		writeJSON(w, 200, result)
		return
	}
	var input struct {
		WorkItemID string `json:"work_item_id"`
		Logs       string `json:"logs"`
		Steps      string `json:"steps_to_reproduce"`
	}
	if json.Unmarshal(raw, &input) != nil {
		writeDetail(w, 422, "Invalid request", nil)
		return
	}
	if _, ok := body["work_item_id"]; !ok {
		writeFieldErrors(w, missingField("body", "work_item_id"))
		return
	}
	if !uuidPattern.MatchString(input.WorkItemID) {
		writeFieldErrors(w, uuidField([]any{"body", "work_item_id"}, input.WorkItemID))
		return
	}
	client, err := ai.NewClient(s.cfg.AI)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	result, err := s.store.DefectRootCauseCreate(r.Context(), principal(user), input.WorkItemID, input.Logs, input.Steps, client.ChatText)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, 200, result)
}
