package api

import (
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// RegisterValueMapsRoutes registers the project value map endpoint.
func (s *Server) RegisterValueMapsRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/value-map/projects/{project_id}", s.getProjectValueMap)
}

func (s *Server) getProjectValueMap(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	project := r.PathValue("project_id")
	if !uuidPattern.MatchString(project) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), project))
		return
	}
	ctx := r.Context()
	if err := authz.EnsureProjectPermission(ctx, s.poolQuerier(), principal(user), &project, authz.ResourceProjects, authz.ActionView); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	var outcome *string
	if r.URL.Query().Has("outcome") {
		value := r.URL.Query().Get("outcome")
		outcome = &value
	}
	result, err := s.store.ProjectValueMap(ctx, project, outcome)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, result)
}
