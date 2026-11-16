package api

import (
	"encoding/json"
	"errors"
	"net/http"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

type componentResponse struct {
	ID            string  `json:"id"`
	ProjectID     string  `json:"project_id"`
	Name          string  `json:"name"`
	Description   *string `json:"description"`
	LeadID        *string `json:"lead_id"`
	LeadName      *string `json:"lead_name"`
	WorkItemCount int     `json:"work_item_count"`
	CreatedAt     string  `json:"created_at"`
	UpdatedAt     string  `json:"updated_at"`
}

type workItemComponentResponse struct {
	ID            string  `json:"id"`
	WorkItemID    string  `json:"work_item_id"`
	ComponentID   string  `json:"component_id"`
	ComponentName *string `json:"component_name"`
}

func toComponentResponse(component store.Component) componentResponse {
	return componentResponse{
		ID:            component.ID,
		ProjectID:     component.ProjectID,
		Name:          component.Name,
		Description:   component.Description,
		LeadID:        component.LeadID,
		LeadName:      component.LeadName,
		WorkItemCount: component.WorkItemCount,
		CreatedAt:     pythonDateTime(component.CreatedAt),
		UpdatedAt:     pythonDateTime(component.UpdatedAt),
	}
}

func toWorkItemComponentResponse(link store.WorkItemComponentLink) workItemComponentResponse {
	return workItemComponentResponse{
		ID:            link.ID,
		WorkItemID:    link.WorkItemID,
		ComponentID:   link.ComponentID,
		ComponentName: link.ComponentName,
	}
}

func (s *Server) writeComponentError(w http.ResponseWriter, err error) {
	var rule store.RuleError
	var invalid validationError
	switch {
	case errors.As(err, &invalid):
		writeJSON(w, http.StatusUnprocessableEntity, errorBody{Detail: []any{}})
	case errors.As(err, &rule):
		writeDetail(w, rule.Status, rule.Detail, nil)
	case errors.Is(err, store.ErrComponentNotFound):
		writeDetail(w, http.StatusNotFound, "组件不存在", nil)
	case errors.Is(err, store.ErrComponentLinkGone):
		writeDetail(w, http.StatusNotFound, "工作项未关联此组件", nil)
	default:
		s.writeWorkItemError(w, err)
	}
}

// requireComponentAdmin ports the owner/admin gate Python applies to writes.
func (s *Server) requireComponentAdmin(w http.ResponseWriter, r *http.Request, user store.User, projectID string) bool {
	role, err := authz.ProjectRole(r.Context(), s.poolQuerier(), principal(user), &projectID)
	if err != nil {
		s.writeComponentError(w, err)
		return false
	}
	if role != authz.RoleOwner && role != authz.RoleAdmin {
		writeDetail(w, http.StatusForbidden, "需要管理员权限", nil)
		return false
	}
	return true
}

func (s *Server) listComponents(w http.ResponseWriter, r *http.Request) {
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
	components, err := s.store.ListComponents(r.Context(), user.ID, user.Role == "admin", projectID)
	if err != nil {
		s.writeComponentError(w, err)
		return
	}
	response := make([]componentResponse, 0, len(components))
	for _, component := range components {
		response = append(response, toComponentResponse(component))
	}
	writeJSON(w, http.StatusOK, response)
}

type componentBody struct {
	Name        *string
	Description *string
	LeadID      *string
	hasLead     bool
}

func decodeComponentBody(body []byte) (componentBody, error) {
	parsed := componentBody{}
	if len(body) == 0 {
		return parsed, validationError{detail: "name is required"}
	}
	var raw map[string]json.RawMessage
	if err := json.Unmarshal(body, &raw); err != nil {
		return parsed, validationError{detail: "expected a JSON object"}
	}
	if value, ok := raw["name"]; ok {
		if isNull(value) {
			return parsed, validationError{detail: "name must be a string"}
		}
		name, err := stringValue(value)
		if err != nil {
			return parsed, err
		}
		parsed.Name = &name
	}
	if value, ok := raw["description"]; ok {
		description, err := optionalString(value)
		if err != nil {
			return parsed, err
		}
		parsed.Description = description
	}
	if value, ok := raw["lead_id"]; ok {
		parsed.hasLead = true
		leadID, err := optionalUUID(value)
		if err != nil {
			return parsed, err
		}
		parsed.LeadID = leadID
	}
	return parsed, nil
}

func (s *Server) createComponent(w http.ResponseWriter, r *http.Request) {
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
	body, err := decodeComponentBody(readBody(r))
	if err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if body.Name == nil {
		writeFieldErrors(w, missingField("body", "name"))
		return
	}
	if !s.requireComponentAdmin(w, r, user, projectID) {
		return
	}
	component, err := s.store.CreateComponent(r.Context(), projectID, *body.Name, body.Description, body.LeadID)
	if err != nil {
		s.writeComponentError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, toComponentResponse(component))
}

func (s *Server) getComponent(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	componentID := r.PathValue("componentID")
	if !uuidPattern.MatchString(componentID) {
		writeFieldErrors(w, uuidField(pathLoc("component_id"), componentID))
		return
	}
	component, err := s.store.ComponentByID(r.Context(), componentID)
	if err != nil {
		s.writeComponentError(w, err)
		return
	}
	if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user),
		&component.ProjectID, authz.ResourceProjects, authz.ActionView); err != nil {
		s.writeComponentError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, toComponentResponse(component))
}

func (s *Server) updateComponent(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	componentID := r.PathValue("componentID")
	if !uuidPattern.MatchString(componentID) {
		writeFieldErrors(w, uuidField(pathLoc("component_id"), componentID))
		return
	}
	body, err := decodeComponentBody(readBody(r))
	if err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	component, err := s.store.ComponentByID(r.Context(), componentID)
	if err != nil {
		s.writeComponentError(w, err)
		return
	}
	if !s.requireComponentAdmin(w, r, user, component.ProjectID) {
		return
	}
	updated, err := s.store.UpdateComponent(r.Context(), componentID, body.Name, body.Description, body.LeadID)
	if err != nil {
		s.writeComponentError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, toComponentResponse(updated))
}

func (s *Server) deleteComponent(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	componentID := r.PathValue("componentID")
	if !uuidPattern.MatchString(componentID) {
		writeFieldErrors(w, uuidField(pathLoc("component_id"), componentID))
		return
	}
	component, err := s.store.ComponentByID(r.Context(), componentID)
	if err != nil {
		s.writeComponentError(w, err)
		return
	}
	if !s.requireComponentAdmin(w, r, user, component.ProjectID) {
		return
	}
	if err := s.store.DeleteComponent(r.Context(), componentID); err != nil {
		s.writeComponentError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *Server) listWorkItemComponents(w http.ResponseWriter, r *http.Request) {
	item, _, ok := s.loadWorkItem(w, r, r.PathValue("workItemID"), "view")
	if !ok {
		return
	}
	links, err := s.store.WorkItemComponents(r.Context(), item.ID)
	if err != nil {
		s.writeComponentError(w, err)
		return
	}
	response := make([]workItemComponentResponse, 0, len(links))
	for _, link := range links {
		response = append(response, toWorkItemComponentResponse(link))
	}
	writeJSON(w, http.StatusOK, response)
}

func (s *Server) addWorkItemComponent(w http.ResponseWriter, r *http.Request) {
	item, _, ok := s.loadWorkItem(w, r, r.PathValue("workItemID"), "edit")
	if !ok {
		return
	}
	var raw map[string]json.RawMessage
	if err := json.Unmarshal(readBody(r), &raw); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	value, hasComponent := raw["component_id"]
	if !hasComponent {
		writeFieldErrors(w, missingField("body", "component_id"))
		return
	}
	componentID, err := optionalUUID(value)
	if err != nil || componentID == nil {
		writeFieldErrors(w, uuidField(bodyLoc("component_id"), strings.Trim(string(value), "\"")))
		return
	}
	link, err := s.store.LinkComponent(r.Context(), item.ID, *componentID)
	if err != nil {
		s.writeComponentError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, toWorkItemComponentResponse(link))
}

func (s *Server) removeWorkItemComponent(w http.ResponseWriter, r *http.Request) {
	item, _, ok := s.loadWorkItem(w, r, r.PathValue("workItemID"), "edit")
	if !ok {
		return
	}
	componentID := r.PathValue("componentID")
	if !uuidPattern.MatchString(componentID) {
		writeFieldErrors(w, uuidField(pathLoc("component_id"), componentID))
		return
	}
	if err := s.store.UnlinkComponent(r.Context(), item.ID, componentID); err != nil {
		s.writeComponentError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}
