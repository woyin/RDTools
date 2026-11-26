package api

import (
	"net/http"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterAutomationsRoutes registers /api/v1/automations rule and run endpoints with operation-specific project permissions.
func (s *Server) RegisterAutomationsRoutes(mux *http.ServeMux) {
	const base = " /api/v1/automations"
	routes := map[string]string{"GET /{$}": "list", "POST /{$}": "create", "PUT /{rule_id}": "update", "DELETE /{rule_id}": "delete", "GET /{rule_id}/runs": "runs", "POST /{rule_id}/runs/{run_id}/cancel": "cancel", "POST /{rule_id}/runs/{run_id}/retry": "retry", "POST /{rule_id}/simulate": "simulate"}
	for pattern, op := range routes {
		method, path, _ := strings.Cut(pattern, " ")
		mux.HandleFunc(method+base+path, func(w http.ResponseWriter, r *http.Request) { s.automationEndpoint(w, r, op) })
	}
}

// automationEndpoint validates rule and run identifiers, authorizes the operation and maps store results to HTTP.
func (s *Server) automationEndpoint(w http.ResponseWriter, r *http.Request, op string) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	ctx := r.Context()
	var rule, run *string
	var err error
	if id := r.PathValue("rule_id"); id != "" {
		rule, ok = workflowUUID(w, "rule_id", id, []any{"path"})
		if !ok {
			return
		}
	}
	if id := r.PathValue("run_id"); id != "" {
		run, ok = workflowUUID(w, "run_id", id, []any{"path"})
		if !ok {
			return
		}
	}
	var data map[string]any
	if op == "create" || op == "update" || op == "simulate" {
		data, ok = workflowBody(w, r)
		if !ok {
			return
		}
	}
	project, ok := s.automationAuthorizeProject(w, r, user, op, data, rule, run)
	if !ok {
		return
	}
	var result any
	status := 200
	switch op {
	case "list":
		result, err = s.store.ListAutomationRules(ctx, *project)
	case "create", "update":
		data, ok = automationValidateRule(w, op, data)
		if !ok {
			return
		}
		if op == "create" {
			result, err = s.store.CreateAutomationRule(ctx, *project, user.ID, data)
			status = 201
		} else {
			result, err = s.store.UpdateAutomationRule(ctx, *rule, data)
		}
	case "delete":
		err = s.store.DeleteAutomationRule(ctx, *rule)
		status = 204
	case "runs":
		result, err = s.store.ListAutomationRuns(ctx, *rule, *project)
	case "simulate":
		if !processStringFields(data, "event_payload") {
			workflowInvalid(w)
			return
		}
		result, err = s.store.SimulateAutomationRule(ctx, *rule)
	case "cancel", "retry":
		result, err = s.store.ManageAutomationRun(ctx, *rule, *run, op)
	}
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if status == 204 {
		w.WriteHeader(status)
		return
	}
	writeJSON(w, status, result)
}

func automationValidateRule(w http.ResponseWriter, op string, data map[string]any) (map[string]any, bool) {
	fields := []string{"name", "description", "trigger", "action", "condition", "action_config"}
	if !processStringFields(data, fields...) {
		workflowInvalid(w)
		return nil, false
	}
	if value, exists := data["is_active"]; exists {
		if _, ok := value.(bool); !ok && (value != nil || op == "create") {
			workflowInvalid(w)
			return nil, false
		}
	}
	if v, ok := data["action"].(string); ok && !store.ValidAutomationAction(v) {
		workflowInvalid(w)
		return nil, false
	}
	if v, ok := data["trigger"].(string); ok && !store.ValidAutomationTrigger(v) {
		workflowInvalid(w)
		return nil, false
	}
	data = processFields(data, append(fields, "is_active")...)
	if op == "create" {
		for _, key := range []string{"name", "trigger", "action"} {
			if data[key] == nil {
				writeFieldErrors(w, missingField("body", key))
				return nil, false
			}
		}
	}
	return data, true
}

func (s *Server) automationAuthorizeProject(w http.ResponseWriter, r *http.Request, user store.User, op string, data map[string]any, rule, run *string) (*string, bool) {
	ctx := r.Context()
	var project *string
	var err error
	ok := true
	switch op {
	case "list":
		project, ok = workflowQuery(w, r, "project_id")
	case "create":
		project, ok = workflowUUID(w, "project_id", data["project_id"], []any{"body"})
	default:
		var id string
		if run != nil {
			id, err = s.store.AutomationRunProject(ctx, *rule, *run)
		} else {
			id, err = s.store.AutomationRuleProject(ctx, *rule)
		}
		project = &id
	}
	if !ok {
		return nil, false
	}
	if err != nil {
		s.writeWorkItemError(w, err)
		return nil, false
	}
	if project == nil {
		where := "query"
		if op == "create" {
			where = "body"
		}
		writeFieldErrors(w, missingField(where, "project_id"))
		return nil, false
	}
	action := authz.ActionAdminister
	if op == "list" || op == "runs" {
		action = authz.ActionView
	}
	if err = authz.EnsureProjectPermission(ctx, s.store, principal(user), project, authz.ResourceSettings, action); err != nil {
		s.writeWorkItemError(w, err)
		return nil, false
	}
	return project, true
}
