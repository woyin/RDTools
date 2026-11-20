package api

// F5 (§4.5): the AI schedule suggestion surface.
//
// POST /api/v1/ai/suggest-schedule                                       generate
// GET  /api/v1/sprints/{sprintID}/schedule-suggestions/{suggestionID}    read
// POST /api/v1/sprints/{sprintID}/schedule-suggestions/{suggestionID}/apply   apply
// POST /api/v1/sprints/{sprintID}/schedule-suggestions/{suggestionID}/feedback feedback
// GET  /api/v1/sprints/{sprintID}/schedule-suggestions/{suggestionID}/feedback feedback read

import (
	"context"
	"encoding/json"
	"net/http"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterScheduleRoutes mounts the schedule endpoints. server.go makes one
// call.
func (s *Server) RegisterScheduleRoutes(mux *http.ServeMux) {
	mux.HandleFunc("POST /api/v1/ai/suggest-schedule", s.suggestSchedule)
	// The read route is mounted as a subtree on purpose. A literal
	// "GET /api/v1/sprints/{sprintID}/schedule-suggestions/{suggestionID}" overlaps
	// "GET /api/v1/sprints/projects/{projectID}/velocity" (server.go) and neither
	// pattern is more specific, so Go 1.22 ServeMux panics at registration time.
	// The HTTP contract is unchanged: the literal routes stay more specific and
	// win, and getScheduleSuggestion answers only "schedule-suggestions/<id>".
	mux.HandleFunc("GET /api/v1/sprints/{sprintID}/{tail...}", s.getScheduleSuggestion)
	mux.HandleFunc("POST /api/v1/sprints/{sprintID}/schedule-suggestions/{suggestionID}/apply", s.applyScheduleSuggestion)
	mux.HandleFunc("POST /api/v1/sprints/{sprintID}/schedule-suggestions/{suggestionID}/feedback", s.submitScheduleAdoptionFeedback)
	mux.HandleFunc("GET /api/v1/sprints/{sprintID}/schedule-suggestions/{suggestionID}/feedback", s.readScheduleAdoptionFeedback)
}

type scheduleSuggestionResponse struct {
	ID         string          `json:"id"`
	ProjectID  string          `json:"project_id"`
	SprintID   *string         `json:"sprint_id"`
	Suggestion json.RawMessage `json:"suggestion"`
	CreatedAt  *string         `json:"created_at"`
}

// scheduleGenerateResponse is the reference answer of POST /ai/suggest-schedule:
// the stored id plus the verified plan itself.
type scheduleGenerateResponse struct {
	SuggestionID string          `json:"suggestion_id"`
	Suggestion   json.RawMessage `json:"suggestion"`
}

// verifiedPlan returns the stored plan of one suggestion row.
func verifiedPlan(row store.ScheduleSuggestion) (json.RawMessage, error) {
	var stored map[string]json.RawMessage
	if err := json.Unmarshal(row.Suggestion, &stored); err != nil {
		return nil, err
	}
	if plan, ok := stored["plan"]; ok {
		return plan, nil
	}
	return row.Suggestion, nil
}

func toScheduleSuggestionResponse(row store.ScheduleSuggestion) scheduleSuggestionResponse {
	createdAt := pythonDateTime(row.CreatedAt)
	return scheduleSuggestionResponse{
		ID:         row.ID,
		ProjectID:  row.ProjectID,
		SprintID:   row.SprintID,
		Suggestion: row.Suggestion,
		CreatedAt:  &createdAt,
	}
}

type suggestScheduleBody struct {
	ProjectID           string   `json:"project_id"`
	SprintID            *string  `json:"sprint_id"`
	CapacityStoryPoints *float64 `json:"capacity_story_points"`
}

func (s *Server) suggestSchedule(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	raw := readBody(r)
	var body suggestScheduleBody
	if err := decodeStrict(raw, &body); err != nil {
		writeJSON(w, http.StatusUnprocessableEntity, errorBody{Detail: []any{}})
		return
	}
	if !uuidPattern.MatchString(body.ProjectID) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), body.ProjectID))
		return
	}
	input := store.GenerateScheduleInput{
		ProjectID:           body.ProjectID,
		SprintID:            body.SprintID,
		CapacityStoryPoints: body.CapacityStoryPoints,
	}
	if s.cfg.AI.StubResponses {
		row, err := s.store.CreateStubScheduleSuggestion(r.Context(), principal(user), input)
		if err != nil {
			s.writeAIError(w, err)
			return
		}
		s.writeScheduleSuggestion(w, row)
		return
	}
	client, err := ai.NewClient(s.cfg.AI)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	provider := s.cfg.AI.DefaultProvider
	if provider == "" {
		provider = "openai"
	}
	row, err := s.store.GenerateScheduleSuggestion(
		r.Context(), principal(user), input,
		func(ctx context.Context, messages []ai.Message, maxTokens int) (ai.Completion, error) {
			return client.ChatCompletion(ctx, messages, maxTokens)
		}, provider, client.Model())
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	s.writeScheduleSuggestion(w, row)
}

// writeScheduleSuggestion answers with the id and the verified plan.
func (s *Server) writeScheduleSuggestion(w http.ResponseWriter, row store.ScheduleSuggestion) {
	plan, err := verifiedPlan(row)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, scheduleGenerateResponse{
		SuggestionID: row.ID, Suggestion: plan,
	})
}

func (s *Server) loadSuggestionForSprint(
	w http.ResponseWriter, r *http.Request, sprintID, suggestionID string,
) (store.ScheduleSuggestion, store.User, bool) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return store.ScheduleSuggestion{}, store.User{}, false
	}
	if !uuidPattern.MatchString(suggestionID) || !uuidPattern.MatchString(sprintID) {
		writeFieldErrors(w, uuidField(pathLoc("suggestion_id"), suggestionID))
		return store.ScheduleSuggestion{}, store.User{}, false
	}
	row, err := s.store.ScheduleByID(r.Context(), suggestionID)
	if err != nil {
		s.writeAIError(w, err)
		return store.ScheduleSuggestion{}, store.User{}, false
	}
	if row.SprintID != nil && *row.SprintID != sprintID {
		s.writeAIError(w, &store.AIStatusError{Status: http.StatusNotFound, Detail: "建议不属于该迭代"})
		return store.ScheduleSuggestion{}, store.User{}, false
	}
	if err := s.store.EnsureSprintPermission(r.Context(), principal(user), row.ProjectID, "view"); err != nil {
		s.writeAIError(w, err)
		return store.ScheduleSuggestion{}, store.User{}, false
	}
	return row, user, true
}

// getScheduleSuggestion serves the read route through the subtree pattern
// registered above. Any tail that is not "schedule-suggestions/<id>" is 404.
func (s *Server) getScheduleSuggestion(w http.ResponseWriter, r *http.Request) {
	parts := strings.Split(strings.Trim(r.PathValue("tail"), "/"), "/")
	if len(parts) != 2 || parts[0] != "schedule-suggestions" || parts[1] == "" {
		http.NotFound(w, r)
		return
	}
	row, _, ok := s.loadSuggestionForSprint(w, r, r.PathValue("sprintID"), parts[1])
	if !ok {
		return
	}
	writeJSON(w, http.StatusOK, toScheduleSuggestionResponse(row))
}

type scheduleApplyAssignmentBody struct {
	ItemID          string  `json:"item_id"`
	AssigneeID      *string `json:"assignee_id"`
	ReplaceExisting bool    `json:"replace_existing"`
}

type scheduleApplyBody struct {
	OperationID string                        `json:"operation_id"`
	Assignments []scheduleApplyAssignmentBody `json:"assignments"`
}

func (s *Server) applyScheduleSuggestion(w http.ResponseWriter, r *http.Request) {
	row, user, ok := s.loadSuggestionForSprint(w, r, r.PathValue("sprintID"), r.PathValue("suggestionID"))
	if !ok {
		return
	}
	if err := s.store.EnsureSprintPermission(r.Context(), principal(user), row.ProjectID, "edit"); err != nil {
		s.writeAIError(w, err)
		return
	}
	raw := readBody(r)
	var body scheduleApplyBody
	if err := decodeStrict(raw, &body); err != nil {
		writeJSON(w, http.StatusUnprocessableEntity, errorBody{Detail: []any{}})
		return
	}
	if body.OperationID == "" || len([]rune(body.OperationID)) > 100 {
		writeJSON(w, http.StatusUnprocessableEntity, errorBody{Detail: []any{}})
		return
	}
	if len(body.Assignments) == 0 || len(body.Assignments) > 100 {
		s.writeAIError(w, &store.AIStatusError{Status: http.StatusUnprocessableEntity, Detail: "请至少选择一条建议进行应用"})
		return
	}
	assignments := make([]store.ScheduleAssignment, 0, len(body.Assignments))
	for _, entry := range body.Assignments {
		if !uuidPattern.MatchString(entry.ItemID) {
			s.writeAIError(w, &store.AIStatusError{Status: http.StatusUnprocessableEntity, Detail: "建议中的每个分配都必须关联既有工作事项"})
			return
		}
		assignments = append(assignments, store.ScheduleAssignment{
			ItemID: entry.ItemID, AssigneeID: entry.AssigneeID,
			ReplaceExisting: entry.ReplaceExisting,
		})
	}
	outcome, err := s.store.ApplyScheduleSuggestion(r.Context(), principal(user), row.ID,
		store.ScheduleApplyInput{
			// The path sprint always wins: a body sprint id cannot move the apply.
			SprintID:    r.PathValue("sprintID"),
			OperationID: body.OperationID,
			Assignments: assignments,
		})
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"replayed":   outcome.Replayed,
		"receipt_id": outcome.ReceiptID,
		"created":    outcome.Created,
		"updated":    outcome.Updated,
	})
}

func (s *Server) submitScheduleAdoptionFeedback(w http.ResponseWriter, r *http.Request) {
	row, user, ok := s.loadSuggestionForSprint(w, r, r.PathValue("sprintID"), r.PathValue("suggestionID"))
	if !ok {
		return
	}
	input, ok := decodeFeedbackBody(w, r)
	if !ok {
		return
	}
	feedback, err := s.store.SubmitScheduleFeedback(r.Context(), principal(user),
		r.PathValue("sprintID"), row.ID, input)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, feedback)
}

func (s *Server) readScheduleAdoptionFeedback(w http.ResponseWriter, r *http.Request) {
	row, user, ok := s.loadSuggestionForSprint(w, r, r.PathValue("sprintID"), r.PathValue("suggestionID"))
	if !ok {
		return
	}
	feedback, err := s.store.ReadScheduleFeedback(r.Context(), principal(user),
		r.PathValue("sprintID"), row.ID)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, feedback)
}
