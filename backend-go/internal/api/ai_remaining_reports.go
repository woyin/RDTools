package api

import (
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

func (s *Server) registerAIReportRoutes(mux *http.ServeMux) {
	const base = "/api/v1/ai/project-reports"
	mux.HandleFunc("POST "+base+"/drafts", s.enqueueAIReport)
	mux.HandleFunc("GET "+base+"/drafts/tasks/{task_id}", s.aiReportTask)
	mux.HandleFunc("POST "+base+"/drafts/tasks/{task_id}/cancel", s.aiReportTask)
	mux.HandleFunc("GET "+base+"/drafts", s.listAICoreReports)
	mux.HandleFunc("PUT "+base+"/drafts/{draft_id}", s.reviewAIReport)
	mux.HandleFunc("POST "+base+"/drafts/{draft_id}/decision", s.decideAIReport)
	mux.HandleFunc("GET "+base, s.listAICoreReports)
}

func (s *Server) enqueueAIReport(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	var body store.ProjectReportDraftJob
	if !decodeAICoreBody(w, r, &body) {
		return
	}
	if !s.aiCoreProject(w, r, user, body.ProjectID, authz.ResourceProjects, authz.ActionView) {
		return
	}
	if !s.aiReportProjectOrg(w, r, user, body.ProjectID) {
		return
	}
	if body.ReportType == "retrospective" && (!uuidPattern.MatchString(body.SprintID) || body.DateFrom != "" || body.DateTo != "") {
		writeDetail(w, 422, "迭代回顾必须指定迭代，日期由迭代确定", nil)
		return
	}
	body.UserID = user.ID
	result, err := s.store.EnqueueProjectReportDraft(r.Context(), body)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, 202, result)
}

func (s *Server) aiReportTask(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	project, id := r.URL.Query().Get("project_id"), r.PathValue("task_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("task_id"), id))
		return
	}
	if !s.aiCoreProject(w, r, user, project, authz.ResourceProjects, authz.ActionView) {
		return
	}
	if !s.aiReportProjectOrg(w, r, user, project) {
		return
	}
	result, err := s.store.ProjectReportDraftTask(r.Context(), project, id, r.Method == http.MethodPost)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, 200, result)
}

func (s *Server) listAICoreReports(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	project := r.URL.Query().Get("project_id")
	if !s.aiCoreProject(w, r, user, project, authz.ResourceProjects, authz.ActionView) {
		return
	}
	if !s.aiReportProjectOrg(w, r, user, project) {
		return
	}
	canFinOps, err := s.store.CanViewAIFinOps(r.Context(), principal(user), project)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	if r.URL.Path == "/api/v1/ai/project-reports/drafts" {
		rows, err := s.store.ListCoreAIDrafts(r.Context(), principal(user), project, store.ProjectReportDraftKind, authz.ResourceProjects)
		if err != nil {
			s.writeAIError(w, err)
			return
		}
		drafts := make([]refinementDraftResponse, 0, len(rows))
		for _, row := range rows {
			if !canFinOps {
				row.Payload = store.SanitizeProjectReportDraftPayload(row.Payload)
			}
			drafts = append(drafts, toRefinementDraftResponse(row))
		}
		writeJSON(w, 200, drafts)
		return
	}
	rows, err := s.store.ListPublishedProjectReports(r.Context(), principal(user), project)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, 200, rows)
}

// aiReportProjectOrg enforces strict organization isolation for report routes
// after the project permission check.
func (s *Server) aiReportProjectOrg(w http.ResponseWriter, r *http.Request, user store.User, project string) bool {
	if err := s.store.EnsureProjectOrgAccess(r.Context(), principal(user), project); err != nil {
		s.writeWorkItemError(w, err)
		return false
	}
	return true
}

func (s *Server) reviewAIReport(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	id, ok := aiCoreDraftID(w, r)
	if !ok {
		return
	}
	var body struct {
		ExpectedRevision int    `json:"expected_revision"`
		Summary          string `json:"summary"`
		Highlights       []any  `json:"highlights"`
		Risks            []any  `json:"risks"`
		NextSteps        []any  `json:"next_steps"`
	}
	if err := decodeStrict(readBody(r), &body); err != nil || body.ExpectedRevision < 1 {
		writeDetail(w, 422, "报告草稿更新无效", nil)
		return
	}
	narrative := map[string]any{"summary": body.Summary, "highlights": body.Highlights, "risks": body.Risks, "next_steps": body.NextSteps}
	draft, err := s.store.ReviewProjectReportDraft(r.Context(), principal(user), id, body.ExpectedRevision, narrative)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, 200, toRefinementDraftResponse(draft))
}

func (s *Server) decideAIReport(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	id, ok := aiCoreDraftID(w, r)
	if !ok {
		return
	}
	input, ok := decodeAICoreDecision(w, r)
	if !ok {
		return
	}
	result, err := s.store.DecideProjectReportDraft(r.Context(), principal(user), id, input)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"draft_id": id, "receipt_id": result.ReceiptID, "replayed": result.Replayed, "decision": input.Decision, "created": result.Created})
}

func aiCoreDraftID(w http.ResponseWriter, r *http.Request) (string, bool) {
	id := r.PathValue("draft_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("draft_id"), id))
		return "", false
	}
	return id, true
}

func decodeAICoreDecision(w http.ResponseWriter, r *http.Request) (store.DecisionInput, bool) {
	var body refinementDecisionBody
	if err := decodeStrict(readBody(r), &body); err != nil || (body.Decision != "accept" && body.Decision != "reject") || body.ExpectedRevision < 1 || (body.OperationID != nil && len([]rune(*body.OperationID)) > 100) {
		writeDetail(w, 422, "草稿决策无效", nil)
		return store.DecisionInput{}, false
	}
	operation := ""
	if body.OperationID != nil {
		operation = *body.OperationID
	}
	return store.DecisionInput{Decision: body.Decision, ExpectedRevision: body.ExpectedRevision, OperationID: operation, Note: body.Note, SelectedFields: body.SelectedFields}, true
}
