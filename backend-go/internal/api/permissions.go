package api

import (
	"encoding/json"
	"errors"
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

type rolePermissionResponse struct {
	ID        string  `json:"id"`
	ProjectID *string `json:"project_id"`
	Role      string  `json:"role"`
	Resource  string  `json:"resource"`
	Action    string  `json:"action"`
	Allowed   bool    `json:"allowed"`
	CreatedAt string  `json:"created_at"`
	UpdatedAt string  `json:"updated_at"`
}

type permissionMatrixResponse struct {
	ProjectID   *string                  `json:"project_id"`
	Roles       []string                 `json:"roles"`
	Resources   []string                 `json:"resources"`
	Actions     []string                 `json:"actions"`
	Permissions []rolePermissionResponse `json:"permissions"`
}

func toRolePermissionResponse(item store.RolePermission) rolePermissionResponse {
	return rolePermissionResponse{
		ID:        item.ID,
		ProjectID: item.ProjectID,
		Role:      item.Role,
		Resource:  item.Resource,
		Action:    item.Action,
		Allowed:   item.Allowed,
		CreatedAt: pythonDateTime(item.CreatedAt),
		UpdatedAt: pythonDateTime(item.UpdatedAt),
	}
}

// writePermissionError maps the permission-store failures onto Python's
// responses; everything else falls back to the shared work-item mapping.
func (s *Server) writePermissionError(w http.ResponseWriter, err error) {
	if errors.Is(err, store.ErrRolePermissionNotFound) {
		writeDetail(w, http.StatusNotFound, "权限记录不存在", nil)
		return
	}
	s.writeWorkItemError(w, err)
}

// getPermissionMatrix ports permissions.router.get_permission_matrix. The
// reference materialises defaults on read, so the guard is authentication
// only; the matrix itself is not project-scoped data.
func (s *Server) getPermissionMatrix(w http.ResponseWriter, r *http.Request) {
	if _, failure := s.currentUser(r); failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	var projectID *string
	if raw := r.URL.Query().Get("project_id"); raw != "" {
		if !uuidPattern.MatchString(raw) {
			writeValidationError(w)
			return
		}
		projectID = &raw
	}
	ctx := r.Context()
	if err := s.store.EnsurePermissionDefaults(ctx, s.poolQuerier(), projectID); err != nil {
		s.writePermissionError(w, err)
		return
	}
	items, err := s.store.ListRolePermissions(ctx, s.poolQuerier(), projectID)
	if err != nil {
		s.writePermissionError(w, err)
		return
	}
	rows := make([]rolePermissionResponse, 0, len(items))
	for _, item := range items {
		rows = append(rows, toRolePermissionResponse(item))
	}
	writeJSON(w, http.StatusOK, permissionMatrixResponse{
		ProjectID:   projectID,
		Roles:       authz.Roles,
		Resources:   authz.Resources,
		Actions:     authz.Actions,
		Permissions: rows,
	})
}

// upsertPermission ports permissions.router.upsert_permission.
func (s *Server) upsertPermission(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	var body struct {
		ProjectID *string `json:"project_id"`
		Role      *string `json:"role"`
		Resource  *string `json:"resource"`
		Action    *string `json:"action"`
		Allowed   *bool   `json:"allowed"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeValidationError(w)
		return
	}
	if body.Role == nil || body.Resource == nil || body.Action == nil ||
		!authz.ValidResource(*body.Resource) || !authz.ValidAction(*body.Action) {
		writeValidationError(w)
		return
	}
	if body.ProjectID != nil && !uuidPattern.MatchString(*body.ProjectID) {
		writeValidationError(w)
		return
	}
	allowed := false
	if body.Allowed != nil {
		allowed = *body.Allowed
	}
	ctx := r.Context()
	if err := authz.EnsureProjectPermission(ctx, s.poolQuerier(), principal(user), body.ProjectID,
		authz.ResourceSettings, authz.ActionAdminister); err != nil {
		s.writePermissionError(w, err)
		return
	}
	item, err := s.store.UpsertRolePermission(ctx, s.poolQuerier(), body.ProjectID,
		*body.Role, *body.Resource, *body.Action, allowed)
	if err != nil {
		s.writePermissionError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, toRolePermissionResponse(item))
}

// updatePermission ports permissions.router.update_permission.
func (s *Server) updatePermission(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	permissionID := r.PathValue("permissionID")
	if !uuidPattern.MatchString(permissionID) {
		writeValidationError(w)
		return
	}
	var body struct {
		Allowed *bool `json:"allowed"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil || body.Allowed == nil {
		writeValidationError(w)
		return
	}
	ctx := r.Context()
	item, err := s.store.RolePermissionByID(ctx, s.poolQuerier(), permissionID)
	if err != nil {
		s.writePermissionError(w, err)
		return
	}
	if err := authz.EnsureProjectPermission(ctx, s.poolQuerier(), principal(user), item.ProjectID,
		authz.ResourceSettings, authz.ActionAdminister); err != nil {
		s.writePermissionError(w, err)
		return
	}
	updated, err := s.store.SetRolePermissionAllowed(ctx, s.poolQuerier(), item.ID, *body.Allowed)
	if err != nil {
		s.writePermissionError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, toRolePermissionResponse(updated))
}
