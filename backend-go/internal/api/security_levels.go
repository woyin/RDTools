package api

import (
	"encoding/json"
	"net/http"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterSecurityLevelsRoutes registers project security levels and work-item assignments.
func (s *Server) RegisterSecurityLevelsRoutes(mux *http.ServeMux) {
	for _, pattern := range []string{"GET /projects/{project_id}", "POST /projects/{project_id}", "PUT /{level_id}", "DELETE /{level_id}", "GET /work-items/{work_item_id}", "PUT /work-items/{work_item_id}"} {
		method, path, _ := strings.Cut(pattern, " ")
		mux.HandleFunc(method+" /api/v1/security-levels"+path, s.securityLevelEndpoint)
	}
}

func (s *Server) securityLevelEndpoint(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	project, id, item := r.PathValue("project_id"), r.PathValue("level_id"), r.PathValue("work_item_id")
	for key, value := range map[string]string{"project_id": project, "level_id": id, "work_item_id": item} {
		if value != "" && !uuidPattern.MatchString(value) {
			writeFieldErrors(w, uuidField(pathLoc(key), value))
			return
		}
	}
	var body securityLevelRequest
	if r.Method == http.MethodPut || r.Method == http.MethodPost {
		if err := json.Unmarshal(readBody(r), &body); err != nil {
			writeJSON(w, 422, errorBody{Detail: []any{}})
			return
		}
	}
	ctx := r.Context()
	var data any
	var err error
	status := http.StatusOK
	if item != "" {
		// The Python assignment endpoints require a current user and accept a nullable level ID.
		if r.Method == http.MethodGet {
			data, err = s.store.WorkItemSecurityLevel(ctx, item)
		} else {
			if body.Level != nil && !uuidPattern.MatchString(*body.Level) {
				writeFieldErrors(w, uuidField(bodyLoc("security_level_id"), *body.Level))
				return
			}
			data, err = s.store.SetWorkItemSecurityLevel(ctx, item, body.Level)
		}
	} else {
		s.securityLevelProjectResource(w, r, user, project, id, body)
		return
	}
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if status == http.StatusNoContent {
		w.WriteHeader(status)
		return
	}
	writeJSON(w, status, data)
}

type securityLevelRequest struct {
	Name         *string `json:"name"`
	Description  *string `json:"description"`
	AllowedRoles *string `json:"allowed_roles"`
	Level        *string `json:"security_level_id"`
}

// securityLevelProjectResource resolves project ownership for an existing level and requires project view access for reads or an owner or administrator role for writes.
func (s *Server) securityLevelProjectResource(w http.ResponseWriter, r *http.Request, user store.User, project, id string, body securityLevelRequest) {
	ctx := r.Context()
	var data any
	var err error
	status := http.StatusOK
	if id != "" {
		project, err = s.store.SecurityLevelProject(ctx, id)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
	}
	actor := principal(user)
	if r.Method == http.MethodGet {
		err = authz.EnsureProjectPermission(ctx, s.poolQuerier(), actor, &project, authz.ResourceProjects, authz.ActionView)
	} else {
		var role string
		role, err = authz.ProjectRole(ctx, s.poolQuerier(), actor, &project)
		if err == nil && role != authz.RoleOwner && role != authz.RoleAdmin {
			err = store.RuleError{Status: 403, Detail: "需要管理员权限"}
		}
	}
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	switch r.Method {
	case http.MethodGet:
		data, err = s.store.ListSecurityLevels(ctx, project)
	case http.MethodPost:
		if body.Name == nil {
			writeFieldErrors(w, missingField("body", "name"))
			return
		}
		roles := "owner,admin"
		if body.AllowedRoles != nil {
			roles = *body.AllowedRoles
		}
		data, err = s.store.CreateSecurityLevel(ctx, project, *body.Name, body.Description, roles)
		status = http.StatusCreated
	case http.MethodPut:
		data, err = s.store.UpdateSecurityLevel(ctx, id, body.Name, body.Description, body.AllowedRoles)
	case http.MethodDelete:
		err = s.store.DeleteSecurityLevel(ctx, id)
		status = http.StatusNoContent
	}
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if status == http.StatusNoContent {
		w.WriteHeader(status)
		return
	}
	writeJSON(w, status, data)
}
