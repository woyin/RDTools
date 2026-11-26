package api

import (
	"encoding/json"
	"errors"
	"net/http"
	"regexp"
	"slices"
	"strings"
	"unicode/utf8"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterWorkflowsRoutes registers workflow status, transition, and graph endpoints.
func (s *Server) RegisterWorkflowsRoutes(mux *http.ServeMux) {
	const base = " /api/v1/workflows"
	for _, p := range []string{"GET /statuses", "POST /statuses", "PUT /statuses/{status_id}"} {
		method, path, _ := strings.Cut(p, " ")
		mux.HandleFunc(method+base+path, s.workflowStatusEndpoint)
	}
	for _, p := range []string{"GET /{$}", "POST /{$}", "POST /from-template", "PUT /{transition_id}", "DELETE /{transition_id}", "GET /graph"} {
		method, path, _ := strings.Cut(p, " ")
		mux.HandleFunc(method+base+path, s.workflowTransitionEndpoint)
	}
}

var workflowKey = regexp.MustCompile(`^[a-z][a-z0-9_]{0,49}$`)
var workflowEntities = []string{"requirement", "issue", "work_item", "test_run", "release", "approval"}

func workflowInvalid(w http.ResponseWriter) { writeJSON(w, 422, errorBody{Detail: []any{}}) }

func workflowBody(w http.ResponseWriter, r *http.Request) (map[string]any, bool) {
	var data map[string]any
	if err := json.Unmarshal(readBody(r), &data); err != nil || data == nil {
		workflowInvalid(w)
		return nil, false
	}
	return data, true
}

func workflowUUID(w http.ResponseWriter, key string, value any, location []any) (*string, bool) {
	if value == nil {
		return nil, true
	}
	text, ok := value.(string)
	if !ok || !uuidPattern.MatchString(text) {
		writeFieldErrors(w, uuidField(append(location, key), text))
		return nil, false
	}
	return &text, true
}

func workflowQuery(w http.ResponseWriter, r *http.Request, key string) (*string, bool) {
	if !r.URL.Query().Has(key) {
		return nil, true
	}
	return workflowUUID(w, key, r.URL.Query().Get(key), []any{"query"})
}

func (s *Server) workflowEditor(w http.ResponseWriter, r *http.Request, user store.User, project, team *string) (*string, bool) {
	ctx := r.Context()
	if project == nil && team != nil {
		var err error
		project, err = s.store.WorkflowTeamProject(ctx, *team)
		if err != nil {
			s.writeWorkItemError(w, err)
			return nil, false
		}
	}
	if project == nil {
		writeDetail(w, 400, "工作流必须归属项目或团队", nil)
		return nil, false
	}
	if err := authz.EnsureProjectPermission(ctx, s.store, principal(user), project, authz.ResourceProcesses, authz.ActionAdminister); err != nil {
		s.writeWorkItemError(w, err)
		return nil, false
	}
	return project, true
}

func workflowInteger(value any) (int, bool) {
	n, ok := value.(float64)
	return int(n), ok && n >= -2147483648 && n <= 2147483647 && n == float64(int32(n))
}

// workflowStatusEndpoint dispatches status listing and validates write fields before checking workflow editor permissions.
func (s *Server) workflowStatusEndpoint(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	ctx := r.Context()
	if r.Method == http.MethodGet {
		s.workflowStatusList(w, r, user)
		return
	}
	data, ok := workflowBody(w, r)
	if !ok {
		return
	}
	create := r.Method == http.MethodPost
	fields := []string{"name", "position", "is_active"}
	if create {
		fields = []string{"project_id", "key", "name", "category", "position"}
	}
	for key := range data {
		if !slices.Contains(fields, key) {
			workflowInvalid(w)
			return
		}
	}
	if raw, exists := data["name"]; exists && raw != nil {
		name, ok := raw.(string)
		name = strings.TrimSpace(name)
		if !ok || name == "" || utf8.RuneCountInString(name) > 80 {
			workflowInvalid(w)
			return
		}
		data["name"] = name
	}
	position := 100
	if raw := data["position"]; raw != nil {
		position, ok = workflowInteger(raw)
		if !ok || position < 0 {
			workflowInvalid(w)
			return
		}
	}
	if raw := data["is_active"]; raw != nil {
		if _, ok := raw.(bool); !ok {
			workflowInvalid(w)
			return
		}
	}
	if create {
		s.workflowStatusCreate(w, r, user, data, position)
		return
	}
	id, ok := workflowUUID(w, "status_id", r.PathValue("status_id"), []any{"path"})
	if !ok {
		return
	}
	project, err := s.store.WorkflowStatusProject(ctx, *id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if _, ok = s.workflowEditor(w, r, user, &project, nil); !ok {
		return
	}
	result, err := s.store.UpdateWorkflowStatus(ctx, *id, data)
	if err != nil {
		var inUse store.WorkflowStatusInUse
		if errors.As(err, &inUse) {
			writeJSON(w, 409, errorBody{Detail: map[string]any{"message": inUse.Error(), "work_item_count": inUse.Count}})
			return
		}
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, result)
}

// workflowTransitionEndpoint dispatches transition queries and checks workflow editor permissions for mutations.
func (s *Server) workflowTransitionEndpoint(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	ctx := r.Context()
	if r.Method == http.MethodGet {
		s.workflowTransitionList(w, r)
		return
	}
	var data map[string]any
	if r.Method != http.MethodDelete {
		data, ok = workflowBody(w, r)
		if !ok {
			return
		}
	}
	texts := []string{"name", "from_status", "to_status", "role_required", "guard_description", "automation_hint", "node_color"}
	fields := append(slices.Clone(texts), "sort_order", "node_position_x", "node_position_y", "is_active", "is_terminal")
	if r.Method == http.MethodPost {
		project, ok := workflowUUID(w, "project_id", data["project_id"], []any{"body"})
		if !ok {
			return
		}
		team, ok := workflowUUID(w, "team_id", data["team_id"], []any{"body"})
		if !ok {
			return
		}
		entity, ok := data["entity_type"].(string)
		if !ok || !slices.Contains(workflowEntities, entity) {
			workflowInvalid(w)
			return
		}
		resolved, ok := s.workflowEditor(w, r, user, project, team)
		if !ok {
			return
		}
		template := strings.HasSuffix(r.URL.Path, "/from-template")
		entries := workflowTemplate(entity)
		if !template {
			data = processFields(data, fields...)
			if !workflowTransitionBody(data, texts, true) {
				workflowInvalid(w)
				return
			}
			entries = []map[string]any{data}
		}
		for i, entry := range entries {
			entry["entity_type"], entry["project_id"], entry["team_id"] = entity, project, team
			if template {
				entry["sort_order"] = (i + 1) * 10
			}
		}
		result, err := s.store.InsertWorkflowTransitions(ctx, resolved, entries, !template)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		if template {
			writeJSON(w, 200, result)
		} else {
			writeJSON(w, 201, result[0])
		}
		return
	}
	id, ok := workflowUUID(w, "transition_id", r.PathValue("transition_id"), []any{"path"})
	if !ok {
		return
	}
	current, err := s.store.WorkflowTransition(ctx, *id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	var scope struct {
		Project *string `json:"project_id"`
		Team    *string `json:"team_id"`
	}
	if err := json.Unmarshal(current, &scope); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	project, ok := s.workflowEditor(w, r, user, scope.Project, scope.Team)
	if !ok {
		return
	}
	if r.Method == http.MethodDelete {
		if err = s.store.DeleteWorkflowTransition(ctx, *id); err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		w.WriteHeader(204)
		return
	}
	data = processFields(data, fields...)
	if !workflowTransitionBody(data, texts, false) {
		workflowInvalid(w)
		return
	}
	result, err := s.store.UpdateWorkflowTransition(ctx, *id, project, data)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, result)
}

// workflowTransitionBody validates transition fields, including the additional constraints on creation.
func workflowTransitionBody(data map[string]any, texts []string, create bool) bool {
	if !processStringFields(data, texts...) {
		return false
	}
	if create {
		for _, key := range []string{"name", "from_status", "to_status"} {
			if data[key] == nil {
				return false
			}
		}
	}
	for _, key := range []string{"sort_order", "node_position_x", "node_position_y"} {
		if raw, exists := data[key]; exists {
			if raw == nil {
				if create && key == "sort_order" {
					return false
				}
				continue
			}
			if _, ok := workflowInteger(raw); !ok {
				return false
			}
		}
	}
	for _, key := range []string{"is_active", "is_terminal"} {
		if raw, exists := data[key]; exists {
			if _, ok := raw.(bool); !ok && (raw != nil || create) {
				return false
			}
		}
	}
	return true
}

func (s *Server) workflowStatusList(w http.ResponseWriter, r *http.Request, user store.User) {
	ctx := r.Context()
	project, ok := workflowQuery(w, r, "project_id")
	if !ok {
		return
	}
	if project == nil {
		writeFieldErrors(w, missingField("query", "project_id"))
		return
	}
	if err := authz.EnsureProjectPermission(ctx, s.store, principal(user), project, authz.ResourceWorkItems, authz.ActionView); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	statuses, err := s.store.ListWorkflowStatuses(ctx, *project)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, statuses)
}

func (s *Server) workflowStatusCreate(w http.ResponseWriter, r *http.Request, user store.User, data map[string]any, position int) {
	ctx := r.Context()
	project, ok := workflowUUID(w, "project_id", data["project_id"], []any{"body"})
	if !ok {
		return
	}
	if project == nil {
		writeFieldErrors(w, missingField("body", "project_id"))
		return
	}
	if _, ok = s.workflowEditor(w, r, user, project, nil); !ok {
		return
	}
	key, k := data["key"].(string)
	name, n := data["name"].(string)
	category, c := data["category"].(string)
	value, hasPosition := data["position"]
	if !k || !n || !c || (hasPosition && value == nil) {
		workflowInvalid(w)
		return
	}
	if !workflowKey.MatchString(key) {
		writeDetail(w, 422, "状态 key 必须是以小写字母开头的 slug（仅含小写字母、数字和下划线）", nil)
		return
	}
	if !slices.Contains([]string{"todo", "in_progress", "done"}, category) {
		writeDetail(w, 422, "状态分类必须是 todo、in_progress 或 done", nil)
		return
	}
	result, err := s.store.CreateWorkflowStatus(ctx, *project, key, name, category, position)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 201, result)
}

func (s *Server) workflowTransitionList(w http.ResponseWriter, r *http.Request) {
	ctx := r.Context()
	project, ok := workflowQuery(w, r, "project_id")
	if !ok {
		return
	}
	team, ok := workflowQuery(w, r, "team_id")
	if !ok {
		return
	}
	graph := strings.HasSuffix(r.URL.Path, "/graph")
	var entity *string
	if r.URL.Query().Has("entity_type") || graph {
		value := "work_item"
		if r.URL.Query().Has("entity_type") {
			value = r.URL.Query().Get("entity_type")
		}
		if !slices.Contains(workflowEntities, value) {
			workflowInvalid(w)
			return
		}
		entity = &value
	}
	result, err := s.store.ListWorkflowTransitions(ctx, project, team, entity)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if graph {
		response, err := buildWorkflowGraph(project, team, *entity, result)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		writeJSON(w, 200, response)
	} else {
		writeJSON(w, 200, result)
	}
}
