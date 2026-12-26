package api

import (
	"encoding/json"
	"errors"
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterSCIMGroupMappingRoutes registers the administrator-only SCIM group
// mapping surface. Public route registration is intentionally left to the
// integrator; the SCIM service token endpoints stay in RegisterSCIMRoutes.
func (s *Server) RegisterSCIMGroupMappingRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/enterprise/scim/group-mappings", s.listSCIMGroupMappings)
	mux.HandleFunc("POST /api/v1/enterprise/scim/group-mappings", s.createSCIMGroupMapping)
	mux.HandleFunc("DELETE /api/v1/enterprise/scim/group-mappings/{mapping_id}", s.deleteSCIMGroupMapping)
}

func (s *Server) writeSCIMGroupMappingError(w http.ResponseWriter, err error) {
	var rule store.RuleError
	switch {
	case errors.As(err, &rule):
		writeDetail(w, rule.Status, rule.Detail, nil)
	case errors.Is(err, store.ErrNotFound):
		writeDetail(w, http.StatusNotFound, "映射不存在", nil)
	default:
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
	}
}

func (s *Server) listSCIMGroupMappings(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireAdmin(w, r); !ok {
		return
	}
	items, err := s.store.ListSCIMGroupMappings(r.Context(), r.URL.Query().Get("organization_id"))
	if err != nil {
		s.writeSCIMGroupMappingError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"items": items})
}

func (s *Server) createSCIMGroupMapping(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireAdmin(w, r)
	if !ok {
		return
	}
	var body struct {
		OrganizationID string `json:"organization_id"`
		TeamID         string `json:"team_id"`
		ExternalID     string `json:"external_id"`
		DisplayName    string `json:"display_name"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeDetail(w, http.StatusBadRequest, "请求体不是有效的映射", nil)
		return
	}
	if !uuidPattern.MatchString(body.OrganizationID) || !uuidPattern.MatchString(body.TeamID) {
		writeDetail(w, http.StatusBadRequest, "organization_id 与 team_id 必须为 UUID", nil)
		return
	}
	mapping, err := s.store.CreateSCIMGroupMapping(r.Context(), user.ID, body.OrganizationID, body.TeamID, body.ExternalID, body.DisplayName)
	if err != nil {
		s.writeSCIMGroupMappingError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, mapping)
}

func (s *Server) deleteSCIMGroupMapping(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireAdmin(w, r)
	if !ok {
		return
	}
	mappingID := r.PathValue("mapping_id")
	if !uuidPattern.MatchString(mappingID) {
		writeDetail(w, http.StatusNotFound, "映射不存在", nil)
		return
	}
	if err := s.store.DeleteSCIMGroupMapping(r.Context(), user.ID, mappingID); err != nil {
		s.writeSCIMGroupMappingError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}
