package api

import (
	"net/http"
	"strconv"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// Sprint report endpoints. The reference is app/sprint_reports/router.py; the
// permission there is projects.view, not sprints.view.

func (s *Server) sprintReportProject(w http.ResponseWriter, r *http.Request) (store.User, string, bool) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return store.User{}, "", false
	}
	sprintID := r.PathValue("sprintID")
	if !uuidPattern.MatchString(sprintID) {
		writeFieldErrors(w, uuidField(pathLoc("sprint_id"), sprintID))
		return store.User{}, "", false
	}
	if err := s.store.RequireSprintProjectPermission(r.Context(), principal(user), sprintID, authz.ActionView); err != nil {
		s.writeSprintError(w, err)
		return store.User{}, "", false
	}
	return user, sprintID, true
}

func (s *Server) sprintBurndown(w http.ResponseWriter, r *http.Request) {
	_, sprintID, ok := s.sprintReportProject(w, r)
	if !ok {
		return
	}
	data, err := s.store.Burndown(r.Context(), sprintID)
	if err != nil {
		s.writeSprintError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, data)
}

func (s *Server) sprintBurnup(w http.ResponseWriter, r *http.Request) {
	_, sprintID, ok := s.sprintReportProject(w, r)
	if !ok {
		return
	}
	data, err := s.store.Burnup(r.Context(), sprintID)
	if err != nil {
		s.writeSprintError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, data)
}

func (s *Server) sprintCumulativeFlow(w http.ResponseWriter, r *http.Request) {
	_, sprintID, ok := s.sprintReportProject(w, r)
	if !ok {
		return
	}
	data, err := s.store.CumulativeFlow(r.Context(), sprintID)
	if err != nil {
		s.writeSprintError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, data)
}

func (s *Server) projectVelocity(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	projectID := r.PathValue("projectID")
	if !uuidPattern.MatchString(projectID) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), projectID))
		return
	}
	limit := 10
	if value := r.URL.Query().Get("limit"); value != "" {
		parsed, err := strconv.Atoi(value)
		if err != nil {
			writeFieldErrors(w, intField(queryLoc("limit"), value))
			return
		}
		if parsed < 1 {
			writeFieldErrors(w, greaterEqual(queryLoc("limit"), parsed, 1))
			return
		}
		if parsed > 200 {
			writeFieldErrors(w, lessEqual(queryLoc("limit"), parsed, 200))
			return
		}
		limit = parsed
	}
	if err := s.store.RequireProjectPermission(r.Context(), principal(user), projectID, authz.ActionView); err != nil {
		s.writeSprintError(w, err)
		return
	}
	data, err := s.store.Velocity(r.Context(), projectID, limit)
	if err != nil {
		s.writeSprintError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, data)
}
