package api

import (
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// RegisterTraceabilityRoutes registers project requirement traceability, matrix and gap analysis endpoints.
func (s *Server) RegisterTraceabilityRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/traceability/projects/{project_id}/requirements", s.traceabilityEndpoint)
	mux.HandleFunc("POST /api/v1/traceability/projects/{project_id}/ai-gap-analysis", s.traceabilityEndpoint)
	mux.HandleFunc("GET /api/v1/traceability/projects/{project_id}/matrix", s.traceabilityMatrixEndpoint)
}

func (s *Server) traceabilityEndpoint(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	project := r.PathValue("project_id")
	if !uuidPattern.MatchString(project) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), project))
		return
	}
	ctx := r.Context()
	if err := authz.EnsureProjectPermission(ctx, s.store, principal(user), &project, authz.ResourceProjects, authz.ActionView); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	result, err := s.store.RequirementTraceabilityScoped(ctx, project, principal(user))
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	response := map[string]any{"project_id": project, "requirements": result}
	if r.Method == http.MethodPost {
		client, err := ai.NewClient(s.cfg.AI)
		if err != nil {
			s.writeAIError(w, err)
			return
		}
		prompt := "请基于以下需求追踪矩阵生成中文缺口分析，指出未覆盖需求、存在失败/阻塞测试的需求、关联缺陷较多的需求，以及发布前建议。\n矩阵：" + string(result)
		completion, err := client.ChatText(ctx, []ai.Message{{Role: "user", Content: prompt}}, 2048)
		if err != nil {
			s.writeAIError(w, err)
			return
		}
		response["analysis"] = completion.Content
	}
	writeJSON(w, 200, response)
}

// traceabilityMatrixEndpoint returns the four-kind bidirectional traceability matrix.
func (s *Server) traceabilityMatrixEndpoint(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	project := r.PathValue("project_id")
	if !uuidPattern.MatchString(project) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), project))
		return
	}
	ctx := r.Context()
	if err := authz.EnsureProjectPermission(ctx, s.store, principal(user), &project, authz.ResourceProjects, authz.ActionView); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	matrix, err := s.store.TraceabilityMatrix(ctx, project, principal(user))
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, matrix)
}
