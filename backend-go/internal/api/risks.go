package api

import (
	"encoding/json"
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterRisksRoutes registers project risk queries, dashboard generation, acknowledgement, and dismissal.
func (s *Server) RegisterRisksRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/projects/{project_id}/risks", s.riskEndpoint)
	mux.HandleFunc("POST /api/v1/projects/{project_id}/risk-dashboard", s.riskEndpoint)
	mux.HandleFunc("PUT /api/v1/projects/risks/{risk_id}/acknowledge", func(w http.ResponseWriter, r *http.Request) { s.updateRisk(w, r, true) })
	mux.HandleFunc("PUT /api/v1/projects/risks/{risk_id}/dismiss", func(w http.ResponseWriter, r *http.Request) { s.updateRisk(w, r, false) })
}

func (s *Server) riskEndpoint(w http.ResponseWriter, r *http.Request) {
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
	if r.Method == http.MethodGet {
		result, err := s.store.ListRisks(ctx, project)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		writeJSON(w, 200, result)
		return
	}
	client, err := ai.NewClient(s.cfg.AI)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	projectContext, err := s.store.RiskDetectionContext(ctx, project)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	completion, err := client.ChatCompletion(ctx, store.HealthMessages(projectContext), 1024)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	var detection struct {
		Risks []store.DetectedRisk `json:"risks"`
	}
	if err = json.Unmarshal([]byte(completion.Content), &detection); err != nil {
		writeDetail(w, 502, "风险检测返回无效 JSON", nil)
		return
	}
	result, err := s.store.RecordRiskDashboard(ctx, project, detection.Risks)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, result)
}

func (s *Server) updateRisk(w http.ResponseWriter, r *http.Request, acknowledge bool) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	id := r.PathValue("risk_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("risk_id"), id))
		return
	}
	ctx := r.Context()
	project, err := s.store.RiskProject(ctx, id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if err = authz.EnsureProjectPermission(ctx, s.store, principal(user), &project, authz.ResourceProjects, authz.ActionEdit); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	status := "dismissed"
	var actor *string
	if acknowledge {
		status = "acknowledged"
		actor = &user.ID
	}
	result, err := s.store.UpdateRiskStatus(ctx, id, status, actor)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, result)
}
