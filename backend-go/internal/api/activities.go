package api

// GET /api/v1/activities/ is the first module of the full-Go wave W1: recent
// activity for one project, scoped by the analytics.view cell and usable as the
// entity history of a work item (JR-U01).

import (
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterActivityRoutes registers GET /api/v1/activities/ for authenticated activity queries.
func (s *Server) RegisterActivityRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/activities/", s.listActivities)
}

type activityResponse struct {
	ID          string  `json:"id"`
	ProjectID   *string `json:"project_id"`
	UserID      *string `json:"user_id"`
	Action      string  `json:"action"`
	EntityType  string  `json:"entity_type"`
	EntityID    string  `json:"entity_id"`
	EntityTitle string  `json:"entity_title"`
	Details     *string `json:"details"`
	CreatedAt   string  `json:"created_at"`
	UserName    *string `json:"user_name"`
}

func toActivityResponse(entry store.ActivityLog) activityResponse {
	return activityResponse{
		ID:          entry.ID,
		ProjectID:   entry.ProjectID,
		UserID:      entry.UserID,
		Action:      entry.Action,
		EntityType:  entry.EntityType,
		EntityID:    entry.EntityID,
		EntityTitle: entry.EntityTitle,
		Details:     entry.Details,
		CreatedAt:   pythonDateTime(entry.CreatedAt),
		UserName:    entry.UserName,
	}
}

func (s *Server) listActivities(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	values := r.URL.Query()
	projectID := values.Get("project_id")
	if !values.Has("project_id") {
		writeFieldErrors(w, missingField("query", "project_id"))
		return
	}
	if !uuidPattern.MatchString(projectID) {
		writeFieldErrors(w, uuidField(queryLoc("project_id"), projectID))
		return
	}
	limit, problem := readQueryInt(r, "limit", 20, 1, 100)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	offset, problem := readQueryInt(r, "offset", 0, 0, int(^uint(0)>>1))
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	query := store.ActivityQuery{ProjectID: projectID, Limit: limit, Offset: offset}
	if entityType := values.Get("entity_type"); values.Has("entity_type") {
		if len([]rune(entityType)) > 100 {
			writeFieldErrors(w, fieldError{Type: "string_too_long", Loc: queryLoc("entity_type"), Msg: "String should have at most 100 characters", Input: entityType})
			return
		}
		query.EntityType = &entityType
	}
	if entityID := values.Get("entity_id"); values.Has("entity_id") {
		if !uuidPattern.MatchString(entityID) {
			writeFieldErrors(w, uuidField(queryLoc("entity_id"), entityID))
			return
		}
		query.EntityID = &entityID
	}
	logs, err := s.store.ListActivities(r.Context(), principal(user), query)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	response := make([]activityResponse, 0, len(logs))
	for _, entry := range logs {
		response = append(response, toActivityResponse(entry))
	}
	writeJSON(w, http.StatusOK, response)
}
