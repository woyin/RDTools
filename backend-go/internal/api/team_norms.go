package api

import (
	"encoding/json"
	"net/http"
)

// RegisterTeamNormsRoutes registers team norm read and write endpoints.
func (s *Server) RegisterTeamNormsRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/teams/{team_id}/norms", s.teamNorms)
	mux.HandleFunc("PUT /api/v1/teams/{team_id}/norms", s.teamNorms)
}

// teamNorms serves GET and PUT for a team's norms. GET returns the stored row
// for the exact scope or an inherited placeholder; PUT upserts with a version
// check and records an activity_logs entry.
func (s *Server) teamNorms(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	teamID, ok := projectCRUDPath(w, r, "team_id")
	if !ok {
		return
	}
	if r.Method == http.MethodGet {
		var projectID *string
		if r.URL.Query().Has("project_id") {
			text := r.URL.Query().Get("project_id")
			id, ok := projectCRUDUUID(text)
			if !ok {
				writeFieldErrors(w, uuidField(queryLoc("project_id"), text))
				return
			}
			projectID = &id
		}
		result, err := s.store.GetTeamNorms(r.Context(), principal(user), teamID, projectID)
		if err != nil {
			s.projectCRUDError(w, err)
			return
		}
		writeJSON(w, 200, result)
		return
	}
	raw, ok := projectCRUDObject(w, r)
	if !ok {
		return
	}
	var projectID *string
	if value, exists := raw["project_id"]; exists && !isNull(value) {
		var text string
		if json.Unmarshal(value, &text) != nil {
			writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc("project_id"), Msg: "Input should be a valid string"})
			return
		}
		id, ok := projectCRUDUUID(text)
		if !ok {
			writeFieldErrors(w, uuidField(bodyLoc("project_id"), text))
			return
		}
		projectID = &id
	}
	normsValue, exists := raw["norms"]
	if !exists {
		writeFieldErrors(w, missingField("body", "norms"))
		return
	}
	var norms map[string]any
	if isNull(normsValue) || json.Unmarshal(normsValue, &norms) != nil || norms == nil {
		writeFieldErrors(w, fieldError{Type: "dict_type", Loc: bodyLoc("norms"), Msg: "Input should be a valid dictionary"})
		return
	}
	var version *int
	if value, exists := raw["version"]; exists && !isNull(value) {
		number, ok := projectCRUDInt(value)
		if !ok {
			writeFieldErrors(w, intField(bodyLoc("version"), string(value)))
			return
		}
		if number < 0 {
			writeFieldErrors(w, greaterEqual(bodyLoc("version"), number, 0))
			return
		}
		version = &number
	}
	result, err := s.store.PutTeamNorms(r.Context(), principal(user), teamID, projectID, norms, version)
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	writeJSON(w, 200, result)
}
