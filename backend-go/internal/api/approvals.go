package api

import (
	"encoding/json"
	"fmt"
	"net/http"
	"slices"
	"strings"
	"unicode/utf8"

	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

func (s *Server) RegisterApprovalsRoutes(mux *http.ServeMux) {
	const base = " /api/v1/approvals"
	routes := map[string]string{"GET /{$}": "list", "GET /{approval_id}": "get", "POST /{$}": "create", "PUT /{approval_id}": "update", "POST /{approval_id}/decision": "decision", "DELETE /{approval_id}": "delete", "POST /{approval_id}/ai-review": "review"}
	for p, op := range routes {
		method, path, _ := strings.Cut(p, " ")
		mux.HandleFunc(method+base+path, func(w http.ResponseWriter, r *http.Request) { s.approvalEndpoint(w, r, op) })
	}
}

var approvalStatuses = []string{"pending", "approved", "rejected", "cancelled"}

func (s *Server) approvalEndpoint(w http.ResponseWriter, r *http.Request, op string) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	ctx := r.Context()
	if op == "list" {
		project, ok := workflowQuery(w, r, "project_id")
		if !ok {
			return
		}
		var status *string
		if r.URL.Query().Has("status") {
			value := r.URL.Query().Get("status")
			if !slices.Contains(approvalStatuses, value) {
				workflowInvalid(w)
				return
			}
			status = &value
		}
		result, err := s.store.ListApprovals(ctx, project, status)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		writeJSON(w, 200, result)
		return
	}
	var data map[string]any
	if r.Method == http.MethodPost || r.Method == http.MethodPut {
		data, ok = workflowBody(w, r)
		if !ok {
			return
		}
	}
	if op == "create" {
		project, ok := workflowUUID(w, "project_id", data["project_id"], []any{"body"})
		if !ok {
			return
		}
		if project == nil {
			writeFieldErrors(w, missingField("body", "project_id"))
			return
		}
		if data["title"] == nil {
			writeFieldErrors(w, missingField("body", "title"))
			return
		}
		if !processStringFields(data, "title", "description", "entity_type") {
			workflowInvalid(w)
			return
		}
		if kind, exists := data["entity_type"]; exists {
			name, _ := kind.(string)
			if !slices.Contains([]string{"requirement", "process", "issue", "test_run", "release", "custom"}, name) {
				workflowInvalid(w)
				return
			}
		}
		for _, key := range []string{"approver_id", "entity_id"} {
			if _, ok := workflowUUID(w, key, data[key], []any{"body"}); !ok {
				return
			}
		}
		if err := authz.EnsureProjectPermission(ctx, s.store, principal(user), project, authz.ResourceApprovals, authz.ActionCreate); err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		result, err := s.store.CreateApproval(ctx, user.ID, processFields(data, "project_id", "entity_type", "entity_id", "title", "description", "approver_id"))
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		writeJSON(w, 201, result)
		return
	}
	id, ok := workflowUUID(w, "approval_id", r.PathValue("approval_id"), []any{"path"})
	if !ok {
		return
	}
	result, err := s.store.ApprovalByID(ctx, *id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if op == "get" {
		writeJSON(w, 200, result)
		return
	}
	var approval struct {
		Project     string `json:"project_id"`
		Kind        string `json:"entity_type"`
		Title       string `json:"title"`
		Description string `json:"description"`
		Status      string `json:"status"`
	}
	if err = json.Unmarshal(result, &approval); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	action := map[string]string{"update": authz.ActionEdit, "decision": authz.ActionApprove, "delete": authz.ActionDelete}[op]
	if action != "" {
		if err = authz.EnsureProjectPermission(ctx, s.store, principal(user), &approval.Project, authz.ResourceApprovals, action); err != nil {
			s.writeWorkItemError(w, err)
			return
		}
	}
	switch op {
	case "delete":
		if err = s.store.DeleteApproval(ctx, *id); err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		w.WriteHeader(204)
		return
	case "update":
		fields := []string{"title", "description", "status", "decision_notes", "ai_review"}
		if !processStringFields(data, fields...) {
			workflowInvalid(w)
			return
		}
		if status, ok := data["status"].(string); ok && !slices.Contains(approvalStatuses, status) {
			workflowInvalid(w)
			return
		}
		if _, ok := workflowUUID(w, "approver_id", data["approver_id"], []any{"body"}); !ok {
			return
		}
		result, err = s.store.UpdateApproval(ctx, *id, processFields(data, append(fields, "approver_id")...))
	case "decision":
		status, ok := data["status"].(string)
		notes, _ := data["decision_notes"].(string)
		override, _ := data["risk_override_reason"].(string)
		if !ok || !slices.Contains(approvalStatuses, status) || !processStringFields(data, "decision_notes", "risk_override_reason") || utf8.RuneCountInString(override) > 2000 {
			workflowInvalid(w)
			return
		}
		result, err = s.store.DecideApproval(ctx, *id, user.ID, principal(user), status, notes, override)
	case "review":
		include := map[string]bool{"include_risks": true, "include_checklist": true}
		for key := range include {
			if value, exists := data[key]; exists {
				flag, ok := value.(bool)
				if !ok {
					workflowInvalid(w)
					return
				}
				include[key] = flag
			}
		}
		client, e := ai.NewClient(s.cfg.AI)
		if e != nil {
			s.writeAIError(w, e)
			return
		}
		desc := approval.Description
		if desc == "" {
			desc = "无"
		}
		label := map[bool]string{true: "True", false: "False"}
		prompt := fmt.Sprintf("请为以下研发审批生成中文审查建议，包含是否建议通过、主要风险、审批人检查清单和补充材料建议。\n是否包含风险：%s\n是否包含检查清单：%s\n审批类型：%s\n标题：%s\n描述：%s\n当前状态：%s", label[include["include_risks"]], label[include["include_checklist"]], approval.Kind, approval.Title, desc, approval.Status)
		completion, e := client.ChatText(ctx, []ai.Message{{Role: "user", Content: prompt}}, 2048)
		if e != nil {
			s.writeAIError(w, e)
			return
		}
		if _, e = s.store.UpdateApproval(ctx, *id, map[string]any{"ai_review": completion.Content}); e != nil {
			s.writeWorkItemError(w, e)
			return
		}
		writeJSON(w, 200, map[string]string{"approval_id": *id, "review": completion.Content})
		return
	}
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, result)
}
