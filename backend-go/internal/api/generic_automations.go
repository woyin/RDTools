package api

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/rql"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterGenericAutomationRoutes registers the generic Trigger + RQL Condition + Multi-Action automation engine endpoints.
func (s *Server) RegisterGenericAutomationRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/automations-v2/projects/{project_id}/rules", s.listGenericAutomationRules)
	mux.HandleFunc("POST /api/v1/automations-v2/projects/{project_id}/rules", s.createGenericAutomationRule)
	mux.HandleFunc("DELETE /api/v1/automations-v2/rules/{rule_id}", s.deleteGenericAutomationRule)
	mux.HandleFunc("POST /api/v1/automations-v2/rules/{rule_id}/dry-run", s.dryRunGenericAutomationRule)
	mux.HandleFunc("GET /api/v1/automations-v2/projects/{project_id}/executions", s.listGenericAutomationExecutions)
}

func (s *Server) listGenericAutomationRules(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	projectID := r.PathValue("project_id")
	if !uuidPattern.MatchString(projectID) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), projectID))
		return
	}
	if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), &projectID, authz.ResourceProjects, authz.ActionView); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	rules, err := s.store.ListGenericAutomationRules(r.Context(), projectID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, rules)
}

func (s *Server) createGenericAutomationRule(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	projectID := r.PathValue("project_id")
	if !uuidPattern.MatchString(projectID) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), projectID))
		return
	}
	if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), &projectID, authz.ResourceProjects, authz.ActionEdit); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	var rule store.GenericAutomationRule
	if err := json.NewDecoder(r.Body).Decode(&rule); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if strings.TrimSpace(rule.RQLCondition) != "" {
		if _, err := rql.Parse(rule.RQLCondition); err != nil {
			writeDetail(w, http.StatusUnprocessableEntity, "RQL 条件语法错误: "+err.Error(), nil)
			return
		}
	}
	rule.ProjectID = projectID
	created, err := s.store.CreateGenericAutomationRule(r.Context(), rule, user.ID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, created)
}

func (s *Server) deleteGenericAutomationRule(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	ruleID := r.PathValue("rule_id")
	if !uuidPattern.MatchString(ruleID) {
		writeFieldErrors(w, uuidField(pathLoc("rule_id"), ruleID))
		return
	}
	rule, err := s.store.GetGenericAutomationRule(r.Context(), ruleID)
	if err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeDetail(w, http.StatusNotFound, "自动化规则不存在", nil)
			return
		}
		s.writeWorkItemError(w, err)
		return
	}
	if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), &rule.ProjectID, authz.ResourceProjects, authz.ActionEdit); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if err := s.store.DeleteGenericAutomationRule(r.Context(), ruleID); err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeDetail(w, http.StatusNotFound, "自动化规则不存在", nil)
			return
		}
		s.writeWorkItemError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *Server) dryRunGenericAutomationRule(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	ruleID := r.PathValue("rule_id")
	if !uuidPattern.MatchString(ruleID) {
		writeFieldErrors(w, uuidField(pathLoc("rule_id"), ruleID))
		return
	}
	rule, err := s.store.GetGenericAutomationRule(r.Context(), ruleID)
	if err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeDetail(w, http.StatusNotFound, "自动化规则不存在", nil)
			return
		}
		s.writeWorkItemError(w, err)
		return
	}
	if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), &rule.ProjectID, authz.ResourceProjects, authz.ActionEdit); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	parsed := &rql.Query{}
	if strings.TrimSpace(rule.RQLCondition) != "" {
		parsed, err = rql.Parse(rule.RQLCondition)
		if err != nil {
			writeDetail(w, http.StatusUnprocessableEntity, "RQL 条件语法错误: "+err.Error(), nil)
			return
		}
	}
	compiled, err := rql.Compile(parsed, rql.Scope{UserID: user.ID, IsAdmin: user.Role == "admin"})
	if err != nil {
		writeDetail(w, http.StatusUnprocessableEntity, "RQL 编译失败: "+err.Error(), nil)
		return
	}
	where := fmt.Sprintf("(%s) AND w.project_id = $%d::uuid", compiled.Where, len(compiled.Args)+1)
	args := append(append([]any{}, compiled.Args...), rule.ProjectID)
	total, _, err := s.store.SearchWorkItemsRQL(r.Context(), where, args, compiled.Order, 10, 0)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	execRecord, err := s.store.RecordGenericAutomationExecution(r.Context(), store.GenericAutomationExecution{
		RuleID:          rule.ID,
		ProjectID:       rule.ProjectID,
		TriggerEvent:    rule.TriggerEvent,
		MatchedItems:    total,
		ActionsExecuted: 0,
		DryRun:          true,
		Status:          "succeeded",
		Summary:         "RQL 干跑完成",
	})
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, execRecord)
}

func (s *Server) listGenericAutomationExecutions(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	projectID := r.PathValue("project_id")
	if !uuidPattern.MatchString(projectID) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), projectID))
		return
	}
	if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), &projectID, authz.ResourceProjects, authz.ActionView); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	limit, problem := readQueryInt(r, "limit", 50, 1, 200)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	items, err := s.store.ListGenericAutomationExecutions(r.Context(), projectID, limit)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, items)
}
