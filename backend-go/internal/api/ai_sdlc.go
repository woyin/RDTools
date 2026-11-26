package api

import (
	"encoding/json"
	"net/http"
	"unicode/utf8"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterAISDLCRoutes registers /api/v1/ai-sdlc endpoints for plan preview, application and drafts.
func (s *Server) RegisterAISDLCRoutes(mux *http.ServeMux) {
	const base = "/api/v1/ai-sdlc"
	mux.HandleFunc("POST "+base+"/preview", s.aiSDLCPlan)
	mux.HandleFunc("POST "+base+"/apply", s.aiSDLCPlan)
	mux.HandleFunc("POST "+base+"/drafts", s.aiSDLCPlan)
	mux.HandleFunc("GET "+base+"/drafts", s.listSDLCDrafts)
	mux.HandleFunc("GET "+base+"/drafts/{draft_id}", s.getSDLCDraft)
	mux.HandleFunc("PUT "+base+"/drafts/{draft_id}", s.updateSDLCDraft)
	mux.HandleFunc("POST "+base+"/drafts/{draft_id}/adopt", s.adoptSDLCDraft)
}

type sdlcDraftResponse struct {
	store.SDLCPayload
	DraftID         string  `json:"draft_id"`
	ProjectID       string  `json:"project_id"`
	Kind            string  `json:"kind"`
	Status          string  `json:"status"`
	Revision        int     `json:"revision"`
	GenerationMode  *string `json:"generation_mode"`
	GenerationModel *string `json:"generation_model"`
	CreatedAt       string  `json:"created_at"`
	UpdatedAt       string  `json:"updated_at"`
}

func asSDLCDraft(draft store.RefinementDraft) (sdlcDraftResponse, error) {
	result := sdlcDraftResponse{DraftID: draft.ID, ProjectID: draft.ProjectID, Kind: draft.Kind, Status: draft.Status, Revision: draft.Revision, GenerationMode: draft.GenerationMode, GenerationModel: draft.GenerationModel, CreatedAt: pythonDateTime(draft.CreatedAt), UpdatedAt: pythonDateTime(draft.UpdatedAt)}
	err := json.Unmarshal(draft.Payload, &result.SDLCPayload)
	return result, err
}

func (s *Server) writeSDLCDraft(w http.ResponseWriter, status int, draft store.RefinementDraft, err error) {
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	response, err := asSDLCDraft(draft)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, status, response)
}

type sdlcPlanResponse struct {
	ProjectID           string           `json:"project_id"`
	RawText             string           `json:"raw_text"`
	ValueOutcome        string           `json:"value_outcome"`
	ValueMetric         string           `json:"value_metric"`
	Stakeholder         string           `json:"stakeholder"`
	BusinessValue       string           `json:"business_value"`
	Requirements        []map[string]any `json:"requirements"`
	TestCases           []map[string]any `json:"test_cases"`
	Created             bool             `json:"created"`
	CreatedRequirements []string         `json:"created_requirement_ids"`
	CreatedWorkItems    []string         `json:"created_work_item_ids"`
	CreatedTestCases    []string         `json:"created_test_case_ids"`
	DraftID             *string          `json:"draft_id"`
	Revision            *int             `json:"revision"`
	GenerationMode      *string          `json:"generation_mode"`
}

func sdlcPreview(project string, payload store.SDLCPayload) sdlcPlanResponse {
	response := sdlcPlanResponse{ProjectID: project, RawText: payload.RawText, ValueOutcome: payload.ValueOutcome, ValueMetric: payload.ValueMetric, Stakeholder: payload.Stakeholder, BusinessValue: payload.BusinessValue, CreatedRequirements: []string{}, CreatedWorkItems: []string{}, CreatedTestCases: []string{}}
	index := map[string]int{}
	for i, req := range payload.Requirements {
		index[req.ItemID] = i
	}
	for _, req := range payload.Requirements {
		var parent any
		if req.ParentItemID != nil {
			parent = index[*req.ParentItemID]
		}
		response.Requirements = append(response.Requirements, map[string]any{"title": req.Title, "description": req.Description, "type": req.Type, "priority": req.Priority, "parent_index": parent, "business_value": req.BusinessValue, "value_outcome": req.ValueOutcome, "value_metric": req.ValueMetric, "stakeholder": req.Stakeholder, "acceptance_criteria": req.AcceptanceCriteria})
	}
	for _, tc := range payload.TestCases {
		response.TestCases = append(response.TestCases, map[string]any{"title": tc.Title, "description": tc.Description, "steps": tc.Steps, "expected_result": tc.ExpectedResult, "priority": tc.Priority, "type": tc.Type, "requirement_index": index[tc.RequirementItemID]})
	}
	return response
}

func (s *Server) aiSDLCPlan(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	var body struct {
		ProjectID string `json:"project_id"`
		RawText   string `json:"raw_text"`
	}
	if !decodeAICoreBody(w, r, &body) {
		return
	}
	if !uuidPattern.MatchString(body.ProjectID) || body.RawText == "" || utf8.RuneCountInString(body.RawText) > 8000 {
		writeDetail(w, 422, "项目 ID 或需求文本无效", nil)
		return
	}
	ctx := r.Context()
	actor := principal(user)
	payload := store.BuildSDLCPlan(body.RawText)
	if r.URL.Path == "/api/v1/ai-sdlc/drafts" {
		draft, err := s.store.CreateSDLCDraft(ctx, actor, body.ProjectID, payload)
		s.writeSDLCDraft(w, 201, draft, err)
		return
	}
	if !s.aiCoreProject(w, r, user, body.ProjectID, authz.ResourceProjects, authz.ActionEdit) {
		return
	}
	response := sdlcPreview(body.ProjectID, payload)
	if r.URL.Path == "/api/v1/ai-sdlc/apply" {
		records, err := s.store.ApplySDLCPlan(ctx, actor, body.ProjectID, payload)
		if err != nil {
			s.writeAIError(w, err)
			return
		}
		response.Created = true
		response.CreatedWorkItems, response.CreatedTestCases = sdlcCreatedIDs(records)
		response.CreatedRequirements = response.CreatedWorkItems
		writeJSON(w, 201, response)
		return
	}
	switch r.URL.Query().Get("persist") {
	case "true", "1", "yes", "on", "True":
		draft, err := s.store.CreateSDLCDraft(ctx, actor, body.ProjectID, payload)
		if err != nil {
			s.writeAIError(w, err)
			return
		}
		response.DraftID, response.Revision, response.GenerationMode = &draft.ID, &draft.Revision, draft.GenerationMode
	case "", "false", "0", "no", "off", "False":
	default:
		writeDetail(w, 422, "persist 必须为布尔值", nil)
		return
	}
	writeJSON(w, 200, response)
}

func (s *Server) listSDLCDrafts(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	project := r.URL.Query().Get("project_id")
	if project != "" && !uuidPattern.MatchString(project) {
		writeFieldErrors(w, uuidField(queryLoc("project_id"), project))
		return
	}
	drafts, err := s.store.ListCoreAIDrafts(r.Context(), principal(user), project, store.SDLCDraftKind, authz.ResourceRequirements)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	result := make([]sdlcDraftResponse, 0, len(drafts))
	for _, draft := range drafts {
		response, err := asSDLCDraft(draft)
		if err != nil {
			s.writeAIError(w, err)
			return
		}
		result = append(result, response)
	}
	writeJSON(w, 200, result)
}

func (s *Server) getSDLCDraft(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	id, ok := aiCoreDraftID(w, r)
	if !ok {
		return
	}
	draft, err := s.store.GetSDLCDraft(r.Context(), principal(user), id)
	s.writeSDLCDraft(w, 200, draft, err)
}

func (s *Server) updateSDLCDraft(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	id, ok := aiCoreDraftID(w, r)
	if !ok {
		return
	}
	var body store.SDLCUpdate
	if !decodeAICoreBody(w, r, &body) {
		return
	}
	if body.ExpectedRevision < 1 {
		writeDetail(w, 422, "草稿版本无效", nil)
		return
	}
	draft, err := s.store.UpdateSDLCDraft(r.Context(), principal(user), id, body)
	s.writeSDLCDraft(w, 200, draft, err)
}

func (s *Server) adoptSDLCDraft(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	id, ok := aiCoreDraftID(w, r)
	if !ok {
		return
	}
	body, ok := decodeAICoreDecision(w, r)
	if !ok {
		return
	}
	result, err := s.store.DecideSDLCDraft(r.Context(), principal(user), id, body)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	items, tests := sdlcCreatedIDs(result.Created)
	writeJSON(w, 200, map[string]any{"draft_id": id, "receipt_id": result.ReceiptID, "replayed": result.Replayed, "decision": body.Decision, "created_work_item_ids": items, "created_requirement_ids": items, "created_test_case_ids": tests})
}

func sdlcCreatedIDs(records []map[string]any) ([]string, []string) {
	items, tests := []string{}, []string{}
	for _, record := range records {
		id := record["id"].(string)
		if record["kind"] == "test_case" {
			tests = append(tests, id)
		} else {
			items = append(items, id)
		}
	}
	return items, tests
}
