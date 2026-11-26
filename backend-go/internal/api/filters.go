package api

import (
	"encoding/json"
	"errors"
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/rql"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

type filterConditionBody struct {
	Field    string          `json:"field"`
	Operator string          `json:"operator"`
	Value    json.RawMessage `json:"value"`
}

type savedFilterBody struct {
	Name       *string                `json:"name"`
	ProjectID  *string                `json:"project_id"`
	IsShared   *bool                  `json:"is_shared"`
	Favorite   *bool                  `json:"favorite"`
	RQL        *string                `json:"rql"`
	Conditions *[]filterConditionBody `json:"conditions"`
	Sort       *map[string]any        `json:"sort"`
}

type savedFilterResponse struct {
	ID         string           `json:"id"`
	Name       string           `json:"name"`
	OwnerID    string           `json:"owner_id"`
	ProjectID  *string          `json:"project_id"`
	IsShared   bool             `json:"is_shared"`
	Favorite   bool             `json:"favorite"`
	RQL        *string          `json:"rql"`
	Conditions []map[string]any `json:"conditions"`
	Sort       map[string]any   `json:"sort"`
	CreatedAt  string           `json:"created_at"`
	UpdatedAt  string           `json:"updated_at"`
}

type filterSearchResponse struct {
	Total int              `json:"total"`
	Items []map[string]any `json:"items"`
}

func filterConditions(body []filterConditionBody) ([]store.FilterCondition, error) {
	conditions := make([]store.FilterCondition, 0, len(body))
	for _, raw := range body {
		condition := store.FilterCondition{Field: raw.Field, Operator: raw.Operator}
		if len(raw.Value) > 0 {
			var value any
			if err := json.Unmarshal(raw.Value, &value); err != nil {
				return nil, err
			}
			condition.Value = value
		}
		conditions = append(conditions, condition)
	}
	return conditions, nil
}

func decodeFilterBody(body []byte) (savedFilterBody, error) {
	parsed := savedFilterBody{}
	if len(body) == 0 {
		return parsed, nil
	}
	if err := json.Unmarshal(body, &parsed); err != nil {
		return parsed, err
	}
	return parsed, nil
}

func decodeConditionsJSON(raw string) []map[string]any {
	parsed := []map[string]any{}
	if raw == "" {
		return parsed
	}
	if err := json.Unmarshal([]byte(raw), &parsed); err != nil {
		return []map[string]any{}
	}
	return parsed
}

func decodeSortJSON(raw *string) map[string]any {
	if raw == nil || *raw == "" {
		return nil
	}
	parsed := map[string]any{}
	if err := json.Unmarshal([]byte(*raw), &parsed); err != nil {
		return nil
	}
	return parsed
}

func toSavedFilterResponse(saved store.SavedFilter) savedFilterResponse {
	return savedFilterResponse{
		ID:         saved.ID,
		Name:       saved.Name,
		OwnerID:    saved.OwnerID,
		ProjectID:  saved.ProjectID,
		IsShared:   saved.IsShared,
		Favorite:   saved.Favorite,
		RQL:        saved.RQL,
		Conditions: decodeConditionsJSON(saved.Conditions),
		Sort:       decodeSortJSON(saved.Sort),
		CreatedAt:  pythonDateTime(saved.CreatedAt),
		UpdatedAt:  pythonDateTime(saved.UpdatedAt),
	}
}

func (s *Server) writeFilterError(w http.ResponseWriter, err error) {
	var rqlErr *rql.Error
	if errors.As(err, &rqlErr) {
		writeRqlError(w, rqlErr)
		return
	}
	if errors.Is(err, store.ErrFilterNotFound) {
		writeDetail(w, http.StatusNotFound, "筛选器不存在", nil)
		return
	}
	s.writeWorkItemError(w, err)
}

// resolveFilterRQL ports filters.router._resolve_rql.
func (s *Server) resolveFilterRQL(
	r *http.Request, rqlText *string, conditions []store.FilterCondition, sort map[string]any,
) (*string, []store.FilterCondition, error) {
	if rqlText != nil && *rqlText != "" {
		if _, err := rql.Parse(*rqlText); err != nil {
			return nil, conditions, err
		}
		return rqlText, conditions, nil
	}
	if len(conditions) > 0 {
		projectKeys, err := s.store.CollectProjectKeys(r.Context(), conditions)
		if err != nil {
			return nil, conditions, err
		}
		converted, _ := store.ConditionsToRQL(conditions, sort, projectKeys)
		return converted, conditions, nil
	}
	return nil, conditions, nil
}

func (s *Server) filterSearch(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	var body struct {
		ProjectID  *string                `json:"project_id"`
		Conditions *[]filterConditionBody `json:"conditions"`
		Sort       *map[string]any        `json:"sort"`
		Limit      *int                   `json:"limit"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if body.Conditions == nil {
		writeFieldErrors(w, missingField("body", "conditions"))
		return
	}
	conditions, err := filterConditions(*body.Conditions)
	if err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if body.ProjectID != nil {
		if !uuidPattern.MatchString(*body.ProjectID) {
			writeFieldErrors(w, uuidField(bodyLoc("project_id"), *body.ProjectID))
			return
		}
		if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user),
			body.ProjectID, authz.ResourceProjects, authz.ActionView); err != nil {
			s.writeWorkItemError(w, err)
			return
		}
	}
	limit := 100
	if body.Limit != nil {
		limit = *body.Limit
	}
	rows, err := s.store.SearchByConditions(r.Context(), conditions, body.ProjectID, body.Sort, limit)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	items := make([]map[string]any, 0, len(rows))
	for _, row := range rows {
		items = append(items, map[string]any{
			"id": row.ID, "title": row.Title, "type": row.Type, "status": row.Status,
			"priority": row.Priority, "project_id": row.ProjectID, "owner_id": row.OwnerID,
			"created_at": pythonDateTime(row.CreatedAt),
		})
	}
	writeJSON(w, http.StatusOK, filterSearchResponse{Total: len(items), Items: items})
}

func (s *Server) createSavedFilter(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	body, err := decodeFilterBody(readBody(r))
	if err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if body.Name == nil {
		writeFieldErrors(w, missingField("body", "name"))
		return
	}
	if body.ProjectID != nil {
		if !uuidPattern.MatchString(*body.ProjectID) {
			writeFieldErrors(w, uuidField(bodyLoc("project_id"), *body.ProjectID))
			return
		}
		if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user),
			body.ProjectID, authz.ResourceProjects, authz.ActionView); err != nil {
			s.writeWorkItemError(w, err)
			return
		}
	}
	conditions := []store.FilterCondition{}
	if body.Conditions != nil {
		conditions, err = filterConditions(*body.Conditions)
		if err != nil {
			writeFieldErrors(w, invalidValue(bodyLoc("conditions"), nil, ""))
			return
		}
	}
	var sort map[string]any
	if body.Sort != nil {
		sort = *body.Sort
	}
	resolvedRQL, resolvedConditions, err := s.resolveFilterRQL(r, body.RQL, conditions, sort)
	if err != nil {
		s.writeFilterError(w, err)
		return
	}
	input := store.SavedFilterInput{
		Name: *body.Name, ProjectID: body.ProjectID, RQL: resolvedRQL,
		Conditions: resolvedConditions, Sort: sort,
	}
	if body.IsShared != nil {
		input.IsShared = *body.IsShared
	}
	if body.Favorite != nil {
		input.Favorite = *body.Favorite
	}
	saved, err := s.store.CreateSavedFilter(r.Context(), user.ID, input)
	if err != nil {
		s.writeFilterError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, toSavedFilterResponse(saved))
}

func (s *Server) listSavedFilters(w http.ResponseWriter, r *http.Request) {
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
	filters, err := s.store.ListSavedFilters(r.Context(), user.ID, projectID)
	if err != nil {
		s.writeFilterError(w, err)
		return
	}
	response := make([]savedFilterResponse, 0, len(filters))
	for _, saved := range filters {
		response = append(response, toSavedFilterResponse(saved))
	}
	writeJSON(w, http.StatusOK, response)
}

// updateSavedFilter validates a partial filter update before handing the actor and submitted fields to storage.
func (s *Server) updateSavedFilter(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	filterID := r.PathValue("filterID")
	if !uuidPattern.MatchString(filterID) {
		writeFieldErrors(w, uuidField(pathLoc("filter_id"), filterID))
		return
	}
	body, err := decodeFilterBody(readBody(r))
	if err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	saved, err := s.store.SavedFilterByID(r.Context(), filterID)
	if err != nil {
		s.writeFilterError(w, err)
		return
	}
	if saved.OwnerID != user.ID {
		writeDetail(w, http.StatusForbidden, "只能修改自己创建的筛选器", nil)
		return
	}
	fields := map[string]any{}
	if body.Name != nil {
		fields["name"] = *body.Name
	}
	if body.IsShared != nil {
		fields["is_shared"] = *body.IsShared
	}
	if body.Favorite != nil {
		fields["favorite"] = *body.Favorite
	}
	if body.RQL != nil || body.Conditions != nil {
		conditions := []store.FilterCondition{}
		if body.Conditions != nil {
			conditions, err = filterConditions(*body.Conditions)
			if err != nil {
				writeFieldErrors(w, invalidValue(bodyLoc("conditions"), nil, ""))
				return
			}
		}
		var sort map[string]any
		if body.Sort != nil {
			sort = *body.Sort
		}
		resolvedRQL, resolvedConditions, err := s.resolveFilterRQL(r, body.RQL, conditions, sort)
		if err != nil {
			s.writeFilterError(w, err)
			return
		}
		fields["rql"] = resolvedRQL
		// A partial update that only sends rql has no legacy conditions to
		// store: the reference keeps the same shape a create produces (an
		// empty list) instead of leaving the previous array behind.
		stored := resolvedConditions
		if stored == nil {
			stored = []store.FilterCondition{}
		}
		fields["conditions"] = encodeConditionsResponse(stored)
	}
	if body.Sort != nil {
		encoded, err := json.Marshal(*body.Sort)
		if err != nil {
			writeFieldErrors(w, invalidValue(bodyLoc("sort"), nil, ""))
			return
		}
		fields["sort"] = string(encoded)
	}
	updated, err := s.store.UpdateSavedFilter(r.Context(), filterID, fields)
	if err != nil {
		s.writeFilterError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, toSavedFilterResponse(updated))
}

func encodeConditionsResponse(conditions []store.FilterCondition) string {
	encoded, err := json.Marshal(conditions)
	if err != nil {
		return "[]"
	}
	return string(encoded)
}

func (s *Server) deleteSavedFilter(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	filterID := r.PathValue("filterID")
	if !uuidPattern.MatchString(filterID) {
		writeFieldErrors(w, uuidField(pathLoc("filter_id"), filterID))
		return
	}
	saved, err := s.store.SavedFilterByID(r.Context(), filterID)
	if err != nil {
		s.writeFilterError(w, err)
		return
	}
	if saved.OwnerID != user.ID {
		writeDetail(w, http.StatusForbidden, "只能删除自己创建的筛选器", nil)
		return
	}
	if err := s.store.DeleteSavedFilter(r.Context(), filterID); err != nil {
		s.writeFilterError(w, err)
		return
	}
	// The Python reference answers 204 with a JSON content type on this
	// endpoint (unlike the components delete), so match it byte for byte.
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusNoContent)
}
