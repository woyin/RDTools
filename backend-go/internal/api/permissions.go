package api

import (
	"encoding/json"
	"errors"
	"net/http"
	"sort"
	"time"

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

// matrixEpoch stamps synthesised cells so a read is byte-stable. A cell that
// was never stored is a snapshot, not a record.
var matrixEpoch = time.Date(1970, 1, 1, 0, 0, 0, 0, time.UTC)

// syntheticCell builds one matrix cell without writing a role_permissions row.
func syntheticCell(
	projectID *string, role, resource, action string,
) rolePermissionResponse {
	stamp := pythonDateTime(matrixEpoch)
	return rolePermissionResponse{
		ID:        authz.CellID(projectID, role, resource, action),
		ProjectID: projectID,
		Role:      role,
		Resource:  resource,
		Action:    action,
		Allowed:   authz.DefaultAllowed(role, resource, action),
		CreatedAt: stamp,
		UpdatedAt: stamp,
	}
}

// recordPermissionAudit writes one audit row per matrix change so a privilege
// grant can always be traced to the administrator who made it. Action is
// "permission.update" for both the upsert and the flip; operation tells them
// apart. A write failure never fails the permission change itself.
func (s *Server) recordPermissionAudit(r *http.Request, actorID *string, operation string, item store.RolePermission) {
	_ = s.store.RecordAudit(r.Context(), store.AuditEntry{
		UserID: actorID, Action: "permission.update", EntityType: "role_permission", EntityID: &item.ID,
		Changes: map[string]any{
			"operation": operation, "project_id": item.ProjectID, "role": item.Role,
			"resource": item.Resource, "action": item.Action, "allowed": item.Allowed,
		},
		IPAddress: stringPointer(auditClientIP(r)), UserAgent: auditUserAgent(r),
	})
}

// getPermissionMatrix ports permissions.router.get_permission_matrix: a
// project matrix needs settings.administer on that project, the global matrix
// needs a global admin, and a read never writes default rows.
func (s *Server) getPermissionMatrix(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	var projectID *string
	if raw := r.URL.Query().Get("project_id"); raw != "" {
		if !uuidPattern.MatchString(raw) {
			writeFieldErrors(w, uuidField(queryLoc("project_id"), raw))
			return
		}
		projectID = &raw
	}
	ctx := r.Context()
	if projectID == nil {
		if user.Role != "admin" {
			writeDetail(w, http.StatusForbidden, "仅管理员可查看全局权限矩阵", nil)
			return
		}
	} else if err := authz.EnsureProjectPermission(ctx, s.poolQuerier(), principal(user), projectID,
		authz.ResourceSettings, authz.ActionAdminister); err != nil {
		s.writePermissionError(w, err)
		return
	}
	items, err := s.store.ListRolePermissions(ctx, s.poolQuerier(), projectID)
	if err != nil {
		s.writePermissionError(w, err)
		return
	}
	stored := map[string]rolePermissionResponse{}
	for _, item := range items {
		stored[item.Role+"\x00"+item.Resource+"\x00"+item.Action] = toRolePermissionResponse(item)
	}
	roles := append([]string{}, authz.Roles...)
	resources := append([]string{}, authz.Resources...)
	actions := append([]string{}, authz.Actions...)
	sort.Strings(roles)
	sort.Strings(resources)
	sort.Strings(actions)
	rows := make([]rolePermissionResponse, 0, len(roles)*len(resources)*len(actions))
	for _, role := range roles {
		for _, resource := range resources {
			for _, action := range actions {
				if cell, ok := stored[role+"\x00"+resource+"\x00"+action]; ok {
					rows = append(rows, cell)
					continue
				}
				rows = append(rows, syntheticCell(projectID, role, resource, action))
			}
		}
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
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if body.Role == nil {
		writeFieldErrors(w, missingField("body", "role"))
		return
	}
	if body.Resource == nil {
		writeFieldErrors(w, missingField("body", "resource"))
		return
	}
	if body.Action == nil {
		writeFieldErrors(w, missingField("body", "action"))
		return
	}
	if !authz.ValidResource(*body.Resource) {
		writeFieldErrors(w, enumField(bodyLoc("resource"), *body.Resource, authz.Resources))
		return
	}
	if !authz.ValidAction(*body.Action) {
		writeFieldErrors(w, enumField(bodyLoc("action"), *body.Action, authz.Actions))
		return
	}
	if body.ProjectID != nil && !uuidPattern.MatchString(*body.ProjectID) {
		writeFieldErrors(w, uuidField(bodyLoc("project_id"), *body.ProjectID))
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
	s.recordPermissionAudit(r, &user.ID, "upsert", item)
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
		writeFieldErrors(w, uuidField(pathLoc("permission_id"), permissionID))
		return
	}
	var body struct {
		Allowed *bool `json:"allowed"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if body.Allowed == nil {
		writeFieldErrors(w, missingField("body", "allowed"))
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
	s.recordPermissionAudit(r, &user.ID, "update", updated)
	writeJSON(w, http.StatusOK, toRolePermissionResponse(updated))
}
