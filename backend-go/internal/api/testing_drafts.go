package api

import (
	"encoding/json"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"net/http"
	"strings"
)

// testCaseDraftEndpoint dispatches generation and listing requests and checks project permissions before serving or changing an existing draft.
func (s *Server) testCaseDraftEndpoint(w http.ResponseWriter, r *http.Request, user store.User, parts []string) {
	if len(parts) == 2 && parts[1] == "generate" && r.Method == "POST" {
		s.testCaseDraftGenerate(w, r, user)
		return
	}
	if len(parts) == 1 && r.Method == "GET" {
		s.testCaseDraftList(w, r, user)
		return
	}
	if len(parts) < 2 || len(parts) > 3 {
		http.NotFound(w, r)
		return
	}
	id := parts[1]
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("draft_id"), id))
		return
	}
	draft, err := s.store.TestCaseDraftByID(r.Context(), id)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	project := draft["project_id"].(string)
	action := authz.ActionView
	if r.Method == "PUT" || r.Method == "POST" {
		action = authz.ActionEdit
	}
	if len(parts) == 3 && parts[2] == "adopt" {
		action = authz.ActionCreate
	}
	if err = authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), &project, authz.ResourceTesting, authz.ActionView); err == nil {
		err = authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), &project, authz.ResourceTesting, action)
	}
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	delete(draft, "original_payload")
	if len(parts) == 2 && r.Method == "GET" {
		writeJSON(w, 200, draft)
		return
	}
	if len(parts) == 2 && r.Method == "PUT" {
		s.testCaseDraftEdit(w, r, id)
		return
	}
	if len(parts) == 3 && r.Method == "POST" && (parts[2] == "adopt" || parts[2] == "reject") {
		s.testCaseDraftDecide(w, r, user, id, parts[2])
		return
	}
	http.NotFound(w, r)
}

func (s *Server) testCaseDraftGenerate(w http.ResponseWriter, r *http.Request, user store.User) {
	var body struct {
		RequirementID     *string  `json:"requirement_id"`
		WorkItemID        *string  `json:"work_item_id"`
		TestType          string   `json:"test_type"`
		AcceptanceItemIDs []string `json:"acceptance_item_ids"`
	}
	body.TestType = "functional"
	if err := json.Unmarshal(readBody(r), &body); err != nil || len(body.AcceptanceItemIDs) > 100 {
		writeJSON(w, 422, errorBody{Detail: []any{}})
		return
	}
	for _, id := range []*string{body.RequirementID, body.WorkItemID} {
		if id != nil && !uuidPattern.MatchString(*id) {
			writeFieldErrors(w, uuidField(bodyLoc("work_item_id"), *id))
			return
		}
	}
	if !testingEnum(w, map[string]any{"type": body.TestType}, "type", "functional performance security usability api integration") {
		return
	}
	var client *ai.Client
	if !s.cfg.AI.StubResponses {
		var err error
		client, err = ai.NewClient(s.cfg.AI)
		if err != nil {
			s.writeAIError(w, err)
			return
		}
	}
	draft, err := s.store.GenerateTestCaseDraft(r.Context(), principal(user), body.RequirementID, body.WorkItemID, body.TestType, body.AcceptanceItemIDs, client)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, 201, draft)
}

func (s *Server) testCaseDraftList(w http.ResponseWriter, r *http.Request, user store.User) {
	skip, limit, ok := testingPage(w, r)
	if !ok {
		return
	}
	project := r.URL.Query().Get("project_id")
	if project != "" && !uuidPattern.MatchString(project) {
		writeFieldErrors(w, uuidField(queryLoc("project_id"), project))
		return
	}
	pending := true
	if value := r.URL.Query().Get("pending_only"); value != "" {
		switch strings.ToLower(value) {
		case "false", "0", "no", "off":
			pending = false
		case "true", "1", "yes", "on":
		default:
			writeJSON(w, 422, errorBody{Detail: []any{}})
			return
		}
	}
	drafts, err := s.store.ListTestCaseDrafts(r.Context(), principal(user), project, pending, skip, limit)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, 200, drafts)
}

func (s *Server) testCaseDraftEdit(w http.ResponseWriter, r *http.Request, id string) {
	var body struct {
		ExpectedRevision int              `json:"expected_revision"`
		Items            []map[string]any `json:"items"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil || body.ExpectedRevision < 1 || len(body.Items) == 0 {
		writeJSON(w, 422, errorBody{Detail: []any{}})
		return
	}
	for _, item := range body.Items {
		if value, present := item["covered_acceptance_item_ids"]; present {
			ids, valid := value.([]any)
			if !valid || len(ids) > 100 {
				writeJSON(w, 422, errorBody{Detail: []any{}})
				return
			}
			for _, id := range ids {
				if _, valid := id.(string); !valid {
					writeJSON(w, 422, errorBody{Detail: []any{}})
					return
				}
			}
		}
		for _, key := range []string{"steps", "expected_result", "item_id"} {
			if value, exists := item[key]; exists && value != nil {
				if _, ok := value.(string); !ok {
					writeJSON(w, 422, errorBody{Detail: []any{}})
					return
				}
			}
		}
	}
	result, e := s.store.EditTestCaseDraft(r.Context(), id, body.ExpectedRevision, body.Items)
	if e != nil {
		s.writeAIError(w, e)
		return
	}
	writeJSON(w, 200, result)
}

func (s *Server) testCaseDraftDecide(w http.ResponseWriter, r *http.Request, user store.User, id, decision string) {
	var body struct {
		OperationID      *string  `json:"operation_id"`
		ExpectedRevision *int     `json:"expected_revision"`
		Feedback         *string  `json:"feedback"`
		ItemIDs          []string `json:"item_ids"`
	}
	raw := readBody(r)
	if len(raw) > 0 {
		if err := json.Unmarshal(raw, &body); err != nil {
			writeJSON(w, 422, errorBody{Detail: []any{}})
			return
		}
	} else if decision == "reject" {
		writeJSON(w, 422, errorBody{Detail: []any{}})
		return
	}
	if body.ExpectedRevision != nil && *body.ExpectedRevision < 1 || body.OperationID != nil && len([]rune(*body.OperationID)) > 100 || body.ItemIDs != nil && len(body.ItemIDs) == 0 {
		writeJSON(w, 422, errorBody{Detail: []any{}})
		return
	}
	if decision == "adopt" {
		body.Feedback = nil
	} else {
		body.ItemIDs = nil
	}
	hash := store.TestCaseDecisionHash(id, decision, body.Feedback, body.ExpectedRevision, body.ItemIDs)
	result, e := s.store.DecideTestCaseDraft(r.Context(), principal(user), id, store.TestingDraftDecision{Accept: decision == "adopt", OperationID: body.OperationID, ExpectedRevision: body.ExpectedRevision, Feedback: body.Feedback, ItemIDs: body.ItemIDs, Hash: hash})
	if e != nil {
		s.writeAIError(w, e)
		return
	}
	writeJSON(w, 200, result)
}
