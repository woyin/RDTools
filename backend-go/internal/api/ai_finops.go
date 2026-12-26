package api

import (
	"encoding/json"
	"math"
	"net/http"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterAIFinOpsRoutes registers the E25 FinOps report, benefit rate and AI
// effort input endpoints. Every route is gated by the explicit ai_finops
// resource (platform administrator or a stored role_permissions grant); the
// ai-finops read never falls back to projects.view and the owner shortcut does
// not apply.
func (s *Server) RegisterAIFinOpsRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/enterprise/projects/{project_id}/ai-finops", s.getProjectAIFinOpsReport)
	mux.HandleFunc("PUT /api/v1/enterprise/projects/{project_id}/ai-finops/rate", s.setProjectBenefitRate)
	mux.HandleFunc("GET /api/v1/projects/{project_id}/ai-effort-inputs", s.listAIEffortInputs)
	mux.HandleFunc("POST /api/v1/projects/{project_id}/ai-effort-inputs", s.createAIEffortInput)
	mux.HandleFunc("PUT /api/v1/ai-effort-inputs/{input_id}", s.updateAIEffortInput)
	mux.HandleFunc("DELETE /api/v1/ai-effort-inputs/{input_id}", s.deleteAIEffortInput)
}

// aiFinOpsProject validates the project id and enforces the explicit ai_finops
// permission for the requested action.
func (s *Server) aiFinOpsProject(w http.ResponseWriter, r *http.Request, action string) (store.User, string, bool) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return store.User{}, "", false
	}
	projectID := r.PathValue("project_id")
	if !uuidPattern.MatchString(projectID) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), projectID))
		return store.User{}, "", false
	}
	if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), &projectID, authz.ResourceAIFinOps, action); err != nil {
		s.writeWorkItemError(w, err)
		return store.User{}, "", false
	}
	if err := s.store.EnsureProjectOrgAccess(r.Context(), principal(user), projectID); err != nil {
		s.writeWorkItemError(w, err)
		return store.User{}, "", false
	}
	return user, projectID, true
}

func (s *Server) getProjectAIFinOpsReport(w http.ResponseWriter, r *http.Request) {
	user, projectID, ok := s.aiFinOpsProject(w, r, authz.ActionView)
	if !ok {
		return
	}
	days, problem := readQueryInt(r, "days", 30, 1, 365)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	report, err := s.store.GetProjectAIFinOpsReport(r.Context(), principal(user), projectID, days)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, report)
}

func (s *Server) setProjectBenefitRate(w http.ResponseWriter, r *http.Request) {
	user, projectID, ok := s.aiFinOpsProject(w, r, authz.ActionEdit)
	if !ok {
		return
	}
	var body map[string]json.RawMessage
	if err := decodeStrict(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	raw, present := body["benefit_hourly_rate_usd"]
	if !present {
		writeFieldErrors(w, missingField("body", "benefit_hourly_rate_usd"))
		return
	}
	var rate *float64
	if err := json.Unmarshal(raw, &rate); err != nil {
		writeFieldErrors(w, fieldError{Type: "float_parsing", Loc: bodyLoc("benefit_hourly_rate_usd"), Msg: "Input should be a valid number"})
		return
	}
	if rate != nil && (math.IsNaN(*rate) || math.IsInf(*rate, 0) || *rate < 0) {
		writeFieldErrors(w, invalidValue(bodyLoc("benefit_hourly_rate_usd"), *rate, "benefit_hourly_rate_usd 必须大于等于 0"))
		return
	}
	saved, err := s.store.SetProjectBenefitRate(r.Context(), principal(user), projectID, rate)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"project_id": projectID, "benefit_hourly_rate_usd": saved})
}

func (s *Server) listAIEffortInputs(w http.ResponseWriter, r *http.Request) {
	user, projectID, ok := s.aiFinOpsProject(w, r, authz.ActionView)
	if !ok {
		return
	}
	query := r.URL.Query()
	filter := store.AIEffortInputFilter{
		From:       strings.TrimSpace(query.Get("from")),
		To:         strings.TrimSpace(query.Get("to")),
		WorkItemID: strings.TrimSpace(query.Get("work_item_id")),
		SprintID:   strings.TrimSpace(query.Get("sprint_id")),
	}
	for name, value := range map[string]string{"from": filter.From, "to": filter.To} {
		if value == "" {
			continue
		}
		if _, err := time.Parse(time.DateOnly, value); err != nil {
			writeFieldErrors(w, dateField(queryLoc(name), value))
			return
		}
	}
	for name, value := range map[string]string{"work_item_id": filter.WorkItemID, "sprint_id": filter.SprintID} {
		if value == "" {
			continue
		}
		if !uuidPattern.MatchString(value) {
			writeFieldErrors(w, uuidField(queryLoc(name), value))
			return
		}
	}
	limit, problem := readQueryInt(r, "limit", 50, 1, 200)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	filter.Limit = limit
	rows, err := s.store.ListAIEffortInputs(r.Context(), principal(user), projectID, filter)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, rows)
}

type aiEffortInputBody struct {
	WorkItemID *string  `json:"work_item_id"`
	SprintID   *string  `json:"sprint_id"`
	UserID     *string  `json:"user_id"`
	Hours      *float64 `json:"hours"`
	Source     *string  `json:"source"`
	OccurredOn *string  `json:"occurred_on"`
	Note       *string  `json:"note"`
}

// decodeAIEffortInputBody parses and validates the shared create/update body.
func decodeAIEffortInputBody(w http.ResponseWriter, r *http.Request) (store.AIEffortInput, bool) {
	var body aiEffortInputBody
	if err := decodeStrict(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return store.AIEffortInput{}, false
	}
	if body.Hours == nil {
		writeFieldErrors(w, missingField("body", "hours"))
		return store.AIEffortInput{}, false
	}
	if body.OccurredOn == nil {
		writeFieldErrors(w, missingField("body", "occurred_on"))
		return store.AIEffortInput{}, false
	}
	if math.IsNaN(*body.Hours) || math.IsInf(*body.Hours, 0) || *body.Hours <= 0 || *body.Hours > 1000 {
		writeFieldErrors(w, invalidValue(bodyLoc("hours"), *body.Hours, "hours 必须大于 0 且不超过 1000"))
		return store.AIEffortInput{}, false
	}
	occurred := strings.TrimSpace(*body.OccurredOn)
	if _, err := time.Parse(time.DateOnly, occurred); err != nil {
		writeFieldErrors(w, dateField(bodyLoc("occurred_on"), occurred))
		return store.AIEffortInput{}, false
	}
	for name, value := range map[string]*string{"work_item_id": body.WorkItemID, "sprint_id": body.SprintID, "user_id": body.UserID} {
		if value == nil || strings.TrimSpace(*value) == "" {
			continue
		}
		if !uuidPattern.MatchString(strings.TrimSpace(*value)) {
			writeFieldErrors(w, uuidField(bodyLoc(name), *value))
			return store.AIEffortInput{}, false
		}
	}
	in := store.AIEffortInput{
		WorkItemID: body.WorkItemID,
		SprintID:   body.SprintID,
		UserID:     body.UserID,
		Hours:      *body.Hours,
		OccurredOn: occurred,
	}
	if body.Source != nil {
		in.Source = strings.TrimSpace(*body.Source)
	}
	if body.Note != nil {
		in.Note = *body.Note
	}
	return in, true
}

func (s *Server) createAIEffortInput(w http.ResponseWriter, r *http.Request) {
	user, projectID, ok := s.aiFinOpsProject(w, r, authz.ActionCreate)
	if !ok {
		return
	}
	in, ok := decodeAIEffortInputBody(w, r)
	if !ok {
		return
	}
	in.ProjectID = projectID
	created, err := s.store.CreateAIEffortInput(r.Context(), principal(user), user.ID, in)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, created)
}

// aiEffortInputForMutation resolves an input id, loads the row (404 when
// missing) and enforces the explicit ai_finops edit/delete permission on the
// owning project.
func (s *Server) aiEffortInputForMutation(w http.ResponseWriter, r *http.Request, action string) (store.AIEffortInput, store.User, bool) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return store.AIEffortInput{}, store.User{}, false
	}
	inputID := r.PathValue("input_id")
	if !uuidPattern.MatchString(inputID) {
		writeFieldErrors(w, uuidField(pathLoc("input_id"), inputID))
		return store.AIEffortInput{}, store.User{}, false
	}
	existing, err := s.store.GetAIEffortInput(r.Context(), principal(user), inputID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return store.AIEffortInput{}, store.User{}, false
	}
	if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), &existing.ProjectID, authz.ResourceAIFinOps, action); err != nil {
		s.writeWorkItemError(w, err)
		return store.AIEffortInput{}, store.User{}, false
	}
	return existing, user, true
}

func (s *Server) updateAIEffortInput(w http.ResponseWriter, r *http.Request) {
	existing, user, ok := s.aiEffortInputForMutation(w, r, authz.ActionEdit)
	if !ok {
		return
	}
	in, ok := decodeAIEffortInputBody(w, r)
	if !ok {
		return
	}
	updated, err := s.store.UpdateAIEffortInput(r.Context(), principal(user), existing.ID, in)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, updated)
}

func (s *Server) deleteAIEffortInput(w http.ResponseWriter, r *http.Request) {
	existing, user, ok := s.aiEffortInputForMutation(w, r, authz.ActionDelete)
	if !ok {
		return
	}
	if err := s.store.DeleteAIEffortInput(r.Context(), principal(user), existing.ID); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}
