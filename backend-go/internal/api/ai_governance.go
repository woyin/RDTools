package api

import (
	"encoding/json"
	"net/http"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterAIGovernanceRoutes registers the AI4Coding governance endpoints for
// DoD policies, spec gates, shared contexts, and pilot metrics.
func (s *Server) RegisterAIGovernanceRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/ai-governance/projects/{project_id}/team-baseline", s.teamBaseline)
	mux.HandleFunc("GET /api/v1/ai-governance/projects/{project_id}/interventions", s.listInterventions)
	mux.HandleFunc("POST /api/v1/ai-governance/projects/{project_id}/interventions/scan", s.scanInterventions)
	mux.HandleFunc("POST /api/v1/ai-governance/projects/{project_id}/interventions/{risk_id}/retrospective", s.createRetrospective)
	mux.HandleFunc("GET /api/v1/ai-governance/projects/{project_id}/interventions/config", s.getInterventionConfig)
	mux.HandleFunc("PUT /api/v1/ai-governance/projects/{project_id}/interventions/config", s.setInterventionConfig)
	mux.HandleFunc("POST /api/v1/ai-governance/projects/{project_id}/knowledge/preview", s.previewKnowledge)
	mux.HandleFunc("POST /api/v1/ai-governance/projects/{project_id}/knowledge/publish", s.publishKnowledge)
	mux.HandleFunc("POST /api/v1/ai-governance/projects/{project_id}/management-assistant", s.managementAssistant)
	mux.HandleFunc("GET /api/v1/ai-governance/work-items/{work_item_id}/coding-plan", s.codingPlan)
	mux.HandleFunc("POST /api/v1/ai-governance/work-items/{work_item_id}/coding-review", s.codingReview)
	mux.HandleFunc("GET /api/v1/ai-governance/work-items/{work_item_id}/coding-context", s.codingContext)
	mux.HandleFunc("GET /api/v1/ai-governance/work-items/{work_item_id}/coding-evidence", s.codingEvidence)
	mux.HandleFunc("GET /api/v1/ai-governance/projects/{project_id}/coding-impact", s.codingImpact)
	mux.HandleFunc("GET /api/v1/ai-governance/projects/{project_id}/flow-diagnosis", s.flowDiagnosis)
	mux.HandleFunc("GET /api/v1/ai-governance/portfolio-risks", s.portfolioRisks)
	mux.HandleFunc("GET /api/v1/ai-governance/dod-clauses", s.aiGovernanceDoDClauses)
	mux.HandleFunc("GET /api/v1/ai-governance/projects/{project_id}/policy", s.getAIGovernancePolicy)
	mux.HandleFunc("PUT /api/v1/ai-governance/projects/{project_id}/policy", s.upsertAIGovernancePolicy)
	mux.HandleFunc("GET /api/v1/ai-governance/projects/{project_id}/spec-gates", s.listAIGovernanceSpecGates)
	mux.HandleFunc("GET /api/v1/ai-governance/work-items/{work_item_id}/spec-gate", s.getAIGovernanceSpecGate)
	mux.HandleFunc("PUT /api/v1/ai-governance/work-items/{work_item_id}/spec-gate", s.upsertAIGovernanceSpecGate)
	mux.HandleFunc("GET /api/v1/ai-governance/work-items/{work_item_id}/dod-checks", s.listAIGovernanceDoDChecks)
	mux.HandleFunc("PUT /api/v1/ai-governance/work-items/{work_item_id}/dod-checks/{clause_key}", s.upsertAIGovernanceDoDCheck)
	mux.HandleFunc("POST /api/v1/ai-governance/work-items/{work_item_id}/evaluate-gate", s.evaluateAIGovernanceGate)
	mux.HandleFunc("GET /api/v1/ai-governance/projects/{project_id}/gate-events", s.listAIGovernanceGateEvents)
	mux.HandleFunc("GET /api/v1/ai-governance/shared-contexts", s.listAIGovernanceSharedContexts)
	mux.HandleFunc("POST /api/v1/ai-governance/shared-contexts", s.createAIGovernanceSharedContext)
	mux.HandleFunc("PUT /api/v1/ai-governance/shared-contexts/{context_id}", s.updateAIGovernanceSharedContext)
	mux.HandleFunc("DELETE /api/v1/ai-governance/shared-contexts/{context_id}", s.deleteAIGovernanceSharedContext)
	mux.HandleFunc("GET /api/v1/ai-governance/projects/{project_id}/pr-metrics", s.listAIGovernancePRMetrics)
	mux.HandleFunc("POST /api/v1/ai-governance/projects/{project_id}/pr-metrics", s.upsertAIGovernancePRMetric)
	mux.HandleFunc("GET /api/v1/ai-governance/projects/{project_id}/metrics", s.getAIGovernanceMetrics)
	mux.HandleFunc("POST /api/v1/ai-governance/projects/{project_id}/sync-alerts", s.syncAIGovernanceAlerts)
	mux.HandleFunc("GET /api/v1/ai-governance/projects/{project_id}/pilot-report", s.getAIGovernancePilotReport)
}

func (s *Server) aiGovernanceProject(w http.ResponseWriter, r *http.Request, action string) (store.User, string, bool) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return store.User{}, "", false
	}
	projectID := r.PathValue("project_id")
	if !uuidPattern.MatchString(projectID) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), projectID))
		return store.User{}, "", false
	}
	if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), &projectID, authz.ResourceProjects, action); err != nil {
		s.writeWorkItemError(w, err)
		return store.User{}, "", false
	}
	if err := s.store.EnsureProjectOrgAccess(r.Context(), principal(user), projectID); err != nil {
		s.writeWorkItemError(w, err)
		return store.User{}, "", false
	}
	return user, projectID, true
}

func (s *Server) aiGovernanceWorkItem(w http.ResponseWriter, r *http.Request, action string) (store.WorkItem, store.User, bool) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return store.WorkItem{}, store.User{}, false
	}
	id := r.PathValue("work_item_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("work_item_id"), id))
		return store.WorkItem{}, store.User{}, false
	}
	item, err := s.store.WorkItemByID(r.Context(), id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return store.WorkItem{}, store.User{}, false
	}
	if err = store.EnsureWorkItemAccess(r.Context(), s.poolQuerier(), user.ID, user.Role == "admin", item, action); err != nil {
		s.writeWorkItemError(w, err)
		return store.WorkItem{}, store.User{}, false
	}
	if item.ProjectID != nil {
		if err = s.store.EnsureProjectOrgAccess(r.Context(), principal(user), *item.ProjectID); err != nil {
			s.writeWorkItemError(w, err)
			return store.WorkItem{}, store.User{}, false
		}
	}
	return item, user, true
}

func decodeAIGovernanceBody(w http.ResponseWriter, r *http.Request, target any) bool {
	if err := json.Unmarshal(readBody(r), target); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return false
	}
	return true
}

func aiGovernanceProjectIDString(item store.WorkItem) string {
	if item.ProjectID == nil {
		return ""
	}
	return *item.ProjectID
}

func (s *Server) aiGovernanceDoDClauses(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireUser(w, r); !ok {
		return
	}
	writeJSON(w, http.StatusOK, store.StandardDoDClauses())
}

type aiGovernancePolicyBody struct {
	PortfolioID            *string   `json:"portfolio_id"`
	EnabledClauses         *[]string `json:"enabled_clauses"`
	EnforceOnDone          *bool     `json:"enforce_on_done"`
	RequireSpecGateOnStart *bool     `json:"require_spec_gate_on_start"`
	MaxPendingReviewsWarn  *int      `json:"max_pending_reviews_warn"`
	MaxPendingReviewsCrit  *int      `json:"max_pending_reviews_crit"`
	ReworkRateWarnPct      *float64  `json:"rework_rate_warn_pct"`
	ReworkRateCritPct      *float64  `json:"rework_rate_crit_pct"`
}

func applyAIGovernancePolicy(policy *store.ProjectDoDPolicy, body aiGovernancePolicyBody) {
	if body.PortfolioID != nil {
		policy.PortfolioID = body.PortfolioID
	}
	if body.EnabledClauses != nil {
		policy.EnabledClauses = *body.EnabledClauses
	}
	if body.EnforceOnDone != nil {
		policy.EnforceOnDone = *body.EnforceOnDone
	}
	if body.RequireSpecGateOnStart != nil {
		policy.RequireSpecGateOnStart = *body.RequireSpecGateOnStart
	}
	if body.MaxPendingReviewsWarn != nil {
		policy.MaxPendingReviewsWarn = *body.MaxPendingReviewsWarn
	}
	if body.MaxPendingReviewsCrit != nil {
		policy.MaxPendingReviewsCrit = *body.MaxPendingReviewsCrit
	}
	if body.ReworkRateWarnPct != nil {
		policy.ReworkRateWarnPct = *body.ReworkRateWarnPct
	}
	if body.ReworkRateCritPct != nil {
		policy.ReworkRateCritPct = *body.ReworkRateCritPct
	}
}

func (s *Server) getAIGovernancePolicy(w http.ResponseWriter, r *http.Request) {
	_, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionView)
	if !ok {
		return
	}
	policy, err := s.store.GetProjectDoDPolicy(r.Context(), projectID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, policy)
}

func (s *Server) upsertAIGovernancePolicy(w http.ResponseWriter, r *http.Request) {
	user, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionEdit)
	if !ok {
		return
	}
	var body aiGovernancePolicyBody
	if !decodeAIGovernanceBody(w, r, &body) {
		return
	}
	policy, err := s.store.GetProjectDoDPolicy(r.Context(), projectID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	applyAIGovernancePolicy(&policy, body)
	policy.ProjectID = projectID
	saved, err := s.store.UpsertProjectDoDPolicy(r.Context(), policy, user.ID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, saved)
}

func (s *Server) listAIGovernanceSpecGates(w http.ResponseWriter, r *http.Request) {
	_, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionView)
	if !ok {
		return
	}
	gates, err := s.store.ListProjectSpecGates(r.Context(), projectID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, gates)
}

func (s *Server) getAIGovernanceSpecGate(w http.ResponseWriter, r *http.Request) {
	item, _, ok := s.aiGovernanceWorkItem(w, r, authz.ActionView)
	if !ok {
		return
	}
	gate, err := s.store.GetWorkItemSpecGate(r.Context(), item.ID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, gate)
}

type aiGovernanceSpecGateBody struct {
	ProblemStatement   *string   `json:"problem_statement"`
	AcceptanceCriteria *string   `json:"acceptance_criteria"`
	NonGoals           *string   `json:"non_goals"`
	SuccessMetrics     *string   `json:"success_metrics"`
	ContextLinks       *[]string `json:"context_links"`
	AIInvolvement      *string   `json:"ai_involvement"`
	AIToolUsed         *string   `json:"ai_tool_used"`
	Confirm            bool      `json:"confirm"`
	MarkReviewed       bool      `json:"mark_reviewed"`
}

func applyAIGovernanceSpecGate(gate *store.WorkItemSpecGate, body aiGovernanceSpecGateBody) {
	if body.ProblemStatement != nil {
		gate.ProblemStatement = *body.ProblemStatement
	}
	if body.AcceptanceCriteria != nil {
		gate.AcceptanceCriteria = *body.AcceptanceCriteria
	}
	if body.NonGoals != nil {
		gate.NonGoals = *body.NonGoals
	}
	if body.SuccessMetrics != nil {
		gate.SuccessMetrics = *body.SuccessMetrics
	}
	if body.ContextLinks != nil {
		gate.ContextLinks = *body.ContextLinks
	}
	if body.AIInvolvement != nil {
		gate.AIInvolvement = *body.AIInvolvement
	}
	if body.AIToolUsed != nil {
		gate.AIToolUsed = *body.AIToolUsed
	}
}

func (s *Server) upsertAIGovernanceSpecGate(w http.ResponseWriter, r *http.Request) {
	item, user, ok := s.aiGovernanceWorkItem(w, r, authz.ActionEdit)
	if !ok {
		return
	}
	var body aiGovernanceSpecGateBody
	if !decodeAIGovernanceBody(w, r, &body) {
		return
	}
	gate, err := s.store.GetWorkItemSpecGate(r.Context(), item.ID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	applyAIGovernanceSpecGate(&gate, body)
	gate.WorkItemID = item.ID
	gate.ProjectID = aiGovernanceProjectIDString(item)
	saved, err := s.store.UpsertWorkItemSpecGate(r.Context(), gate, user.ID, body.Confirm, body.MarkReviewed)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, saved)
}

func (s *Server) listAIGovernanceDoDChecks(w http.ResponseWriter, r *http.Request) {
	item, _, ok := s.aiGovernanceWorkItem(w, r, authz.ActionView)
	if !ok {
		return
	}
	checks, err := s.store.ListWorkItemDoDChecks(r.Context(), item.ID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, checks)
}

type aiGovernanceDoDCheckBody struct {
	Status      *string `json:"status"`
	AuthorID    *string `json:"author_id"`
	VerifierID  *string `json:"verifier_id"`
	SeenRedRef  *string `json:"seen_red_ref"`
	EvidenceURL *string `json:"evidence_url"`
	Note        *string `json:"note"`
	VerifiedAt  *string `json:"verified_at"`
}

func parseAIGovernanceDateTime(value string) (time.Time, error) {
	for _, layout := range []string{time.RFC3339, "2006-01-02T15:04:05", "2006-01-02"} {
		if parsed, err := time.Parse(layout, value); err == nil {
			return parsed, nil
		}
	}
	return time.Time{}, store.RuleError{Status: http.StatusUnprocessableEntity, Detail: "无效的时间格式"}
}

func applyAIGovernanceDoDCheck(check *store.WorkItemDoDCheck, body aiGovernanceDoDCheckBody) error {
	if body.Status != nil {
		check.Status = *body.Status
	}
	if body.AuthorID != nil && *body.AuthorID != "" {
		check.AuthorID = body.AuthorID
	}
	if body.VerifierID != nil && *body.VerifierID != "" {
		check.VerifierID = body.VerifierID
	}
	if body.SeenRedRef != nil {
		check.SeenRedRef = *body.SeenRedRef
	}
	if body.EvidenceURL != nil {
		check.EvidenceURL = *body.EvidenceURL
	}
	if body.Note != nil {
		check.Note = *body.Note
	}
	if body.VerifiedAt != nil && *body.VerifiedAt != "" {
		parsed, err := parseAIGovernanceDateTime(*body.VerifiedAt)
		if err != nil {
			return err
		}
		check.VerifiedAt = &parsed
	}
	return nil
}

func (s *Server) upsertAIGovernanceDoDCheck(w http.ResponseWriter, r *http.Request) {
	item, user, ok := s.aiGovernanceWorkItem(w, r, authz.ActionEdit)
	if !ok {
		return
	}
	clauseKey := r.PathValue("clause_key")
	if clauseKey == "" {
		writeFieldErrors(w, missingField("path", "clause_key"))
		return
	}
	var body aiGovernanceDoDCheckBody
	if !decodeAIGovernanceBody(w, r, &body) {
		return
	}
	authorID := user.ID
	check := store.WorkItemDoDCheck{
		ProjectID:  aiGovernanceProjectIDString(item),
		WorkItemID: item.ID,
		ClauseKey:  clauseKey,
		Status:     "pending",
		AuthorID:   &authorID,
	}
	if err := applyAIGovernanceDoDCheck(&check, body); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	saved, err := s.store.UpsertWorkItemDoDCheck(r.Context(), check, user.ID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, saved)
}

type aiGovernanceEvaluateGateBody struct {
	TargetStatus string `json:"target_status"`
	WaiveReason  string `json:"waive_reason"`
	RecordEvent  *bool  `json:"record_event"`
}

func (s *Server) evaluateAIGovernanceGate(w http.ResponseWriter, r *http.Request) {
	item, user, ok := s.aiGovernanceWorkItem(w, r, authz.ActionEdit)
	if !ok {
		return
	}
	var body aiGovernanceEvaluateGateBody
	if !decodeAIGovernanceBody(w, r, &body) {
		return
	}
	recordEvent := true
	if body.RecordEvent != nil {
		recordEvent = *body.RecordEvent
	}
	result, err := s.store.EvaluateWorkItemDoDGate(r.Context(), item.ID, body.TargetStatus, user.ID, body.WaiveReason, recordEvent)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, result)
}

func (s *Server) listAIGovernanceGateEvents(w http.ResponseWriter, r *http.Request) {
	_, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionView)
	if !ok {
		return
	}
	limit, problem := readQueryInt(r, "limit", 100, 1, 500)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	events, err := s.store.ListProjectDoDGateEvents(r.Context(), projectID, limit)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, events)
}

func (s *Server) listAIGovernanceSharedContexts(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	projectID := r.URL.Query().Get("project_id")
	portfolioID := r.URL.Query().Get("portfolio_id")
	if projectID != "" {
		if !uuidPattern.MatchString(projectID) {
			writeFieldErrors(w, uuidField(queryLoc("project_id"), projectID))
			return
		}
		if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), &projectID, authz.ResourceProjects, authz.ActionView); err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		if err := s.store.EnsureProjectOrgAccess(r.Context(), principal(user), projectID); err != nil {
			s.writeWorkItemError(w, err)
			return
		}
	}
	if portfolioID != "" {
		if !uuidPattern.MatchString(portfolioID) {
			writeFieldErrors(w, uuidField(queryLoc("portfolio_id"), portfolioID))
			return
		}
		if err := s.store.EnsurePortfolioOrgAccess(r.Context(), principal(user), portfolioID); err != nil {
			s.writeWorkItemError(w, err)
			return
		}
	}
	rows, err := s.store.ListSharedContextsScoped(r.Context(), principal(user), projectID, portfolioID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, rows)
}

type aiGovernanceSharedContextBody struct {
	PortfolioID *string `json:"portfolio_id"`
	ProjectID   *string `json:"project_id"`
	Title       *string `json:"title"`
	Category    *string `json:"category"`
	Content     *string `json:"content"`
	SourceURL   *string `json:"source_url"`
	IsActive    *bool   `json:"is_active"`
}

// authorizeAIGovernanceSharedContextProject enforces the project permission
// cell and then the strict-organization boundary for a shared-context scope.
// A strict caller may not attach an entry to another organization's project or
// portfolio, nor leave it unattributed.
func (s *Server) authorizeAIGovernanceSharedContextProject(w http.ResponseWriter, r *http.Request, user store.User, projectID, portfolioID *string, action string) bool {
	if projectID != nil && *projectID != "" {
		if !uuidPattern.MatchString(*projectID) {
			writeFieldErrors(w, uuidField(bodyLoc("project_id"), *projectID))
			return false
		}
		if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), projectID, authz.ResourceProjects, action); err != nil {
			s.writeWorkItemError(w, err)
			return false
		}
	}
	if err := s.store.AuthorizeSharedContextScope(r.Context(), principal(user), projectID, portfolioID); err != nil {
		s.writeWorkItemError(w, err)
		return false
	}
	return true
}

func buildAIGovernanceSharedContext(body aiGovernanceSharedContextBody, id string) store.SharedContext {
	sc := store.SharedContext{
		ID:          id,
		PortfolioID: body.PortfolioID,
		ProjectID:   body.ProjectID,
		Category:    "domain_rule",
		IsActive:    true,
	}
	if body.Title != nil {
		sc.Title = *body.Title
	}
	if body.Category != nil && *body.Category != "" {
		sc.Category = *body.Category
	}
	if body.Content != nil {
		sc.Content = *body.Content
	}
	if body.SourceURL != nil {
		sc.SourceURL = *body.SourceURL
	}
	if body.IsActive != nil {
		sc.IsActive = *body.IsActive
	}
	return sc
}

func (s *Server) createAIGovernanceSharedContext(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	var body aiGovernanceSharedContextBody
	if !decodeAIGovernanceBody(w, r, &body) {
		return
	}
	if !s.authorizeAIGovernanceSharedContextProject(w, r, user, body.ProjectID, body.PortfolioID, authz.ActionEdit) {
		return
	}
	sc := buildAIGovernanceSharedContext(body, "")
	if sc.ProjectID != nil && *sc.ProjectID == "" {
		sc.ProjectID = nil
	}
	if sc.PortfolioID != nil && *sc.PortfolioID == "" {
		sc.PortfolioID = nil
	}
	created, err := s.store.CreateSharedContext(r.Context(), sc, user.ID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, created)
}

func aiGovernanceContextID(w http.ResponseWriter, r *http.Request) (string, bool) {
	id := r.PathValue("context_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("context_id"), id))
		return "", false
	}
	return id, true
}

func (s *Server) updateAIGovernanceSharedContext(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	id, ok := aiGovernanceContextID(w, r)
	if !ok {
		return
	}
	var body aiGovernanceSharedContextBody
	if !decodeAIGovernanceBody(w, r, &body) {
		return
	}
	projectID := body.ProjectID
	if projectID == nil {
		if queryProject := r.URL.Query().Get("project_id"); queryProject != "" {
			projectID = &queryProject
		}
	}
	existing, err := s.store.SharedContextByID(r.Context(), id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if !s.authorizeAIGovernanceSharedContextProject(w, r, user, existing.ProjectID, existing.PortfolioID, authz.ActionEdit) {
		return
	}
	if !s.authorizeAIGovernanceSharedContextProject(w, r, user, projectID, body.PortfolioID, authz.ActionEdit) {
		return
	}
	sc := buildAIGovernanceSharedContext(body, id)
	updated, err := s.store.UpdateSharedContext(r.Context(), id, sc, user.ID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, updated)
}

func (s *Server) deleteAIGovernanceSharedContext(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	id, ok := aiGovernanceContextID(w, r)
	if !ok {
		return
	}
	existing, err := s.store.SharedContextByID(r.Context(), id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if !s.authorizeAIGovernanceSharedContextProject(w, r, user, existing.ProjectID, existing.PortfolioID, authz.ActionEdit) {
		return
	}
	if queryProject := r.URL.Query().Get("project_id"); queryProject != "" {
		if !s.authorizeAIGovernanceSharedContextProject(w, r, user, &queryProject, nil, authz.ActionEdit) {
			return
		}
	}
	if err := s.store.DeleteSharedContext(r.Context(), id); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *Server) listAIGovernancePRMetrics(w http.ResponseWriter, r *http.Request) {
	_, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionView)
	if !ok {
		return
	}
	limit, problem := readQueryInt(r, "limit", 100, 1, 500)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	rows, err := s.store.ListPRReviewMetrics(r.Context(), projectID, limit)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, rows)
}

type aiGovernancePRMetricBody struct {
	WorkItemID     *string `json:"work_item_id"`
	RepositoryName *string `json:"repository_name"`
	PRNumber       *int    `json:"pr_number"`
	PRURL          *string `json:"pr_url"`
	AuthorID       *string `json:"author_id"`
	ReviewerID     *string `json:"reviewer_id"`
	AIAssisted     *bool   `json:"ai_assisted"`
	State          *string `json:"state"`
	OpenedAt       *string `json:"opened_at"`
	MergedAt       *string `json:"merged_at"`
	LinesChanged   *int    `json:"lines_changed"`
	ReworkLines14d *int    `json:"rework_lines_14d"`
}

// buildAIGovernancePRMetric validates and maps PR review metric input into a store record.
func buildAIGovernancePRMetric(projectID string, body aiGovernancePRMetricBody) (store.PRReviewMetric, error) {
	m := store.PRReviewMetric{
		ProjectID:  projectID,
		WorkItemID: body.WorkItemID,
		State:      "open",
		OpenedAt:   time.Now(),
	}
	if body.RepositoryName != nil {
		m.RepositoryName = *body.RepositoryName
	}
	if body.PRNumber != nil {
		m.PRNumber = *body.PRNumber
	}
	if body.PRURL != nil {
		m.PRURL = *body.PRURL
	}
	if body.AuthorID != nil {
		m.AuthorID = body.AuthorID
	}
	if body.ReviewerID != nil {
		m.ReviewerID = body.ReviewerID
	}
	if body.AIAssisted != nil {
		m.AIAssisted = *body.AIAssisted
	}
	if body.State != nil && *body.State != "" {
		m.State = *body.State
	}
	if body.LinesChanged != nil {
		m.LinesChanged = *body.LinesChanged
	}
	if body.ReworkLines14d != nil {
		m.ReworkLines14d = *body.ReworkLines14d
	}
	if body.OpenedAt != nil && *body.OpenedAt != "" {
		parsed, err := parseAIGovernanceDateTime(*body.OpenedAt)
		if err != nil {
			return store.PRReviewMetric{}, err
		}
		m.OpenedAt = parsed
	}
	if body.MergedAt != nil && *body.MergedAt != "" {
		parsed, err := parseAIGovernanceDateTime(*body.MergedAt)
		if err != nil {
			return store.PRReviewMetric{}, err
		}
		m.MergedAt = &parsed
	}
	return m, nil
}

func (s *Server) upsertAIGovernancePRMetric(w http.ResponseWriter, r *http.Request) {
	_, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionEdit)
	if !ok {
		return
	}
	var body aiGovernancePRMetricBody
	if !decodeAIGovernanceBody(w, r, &body) {
		return
	}
	metric, err := buildAIGovernancePRMetric(projectID, body)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	saved, err := s.store.UpsertPRReviewMetric(r.Context(), metric)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, saved)
}

func (s *Server) getAIGovernanceMetrics(w http.ResponseWriter, r *http.Request) {
	_, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionView)
	if !ok {
		return
	}
	days, problem := readQueryInt(r, "days", 30, 1, 365)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	summary, err := s.store.GetAIGovernanceMetrics(r.Context(), projectID, days)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, summary)
}

func (s *Server) syncAIGovernanceAlerts(w http.ResponseWriter, r *http.Request) {
	_, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionEdit)
	if !ok {
		return
	}
	days, problem := readQueryInt(r, "days", 30, 1, 365)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	alerts, err := s.store.SyncAIGovernanceRiskAlerts(r.Context(), projectID, days)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, alerts)
}

func (s *Server) getAIGovernancePilotReport(w http.ResponseWriter, r *http.Request) {
	user, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionView)
	if !ok {
		return
	}
	days, problem := readQueryInt(r, "days", 30, 1, 365)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	report, err := s.store.BuildAIGovernancePilotReport(r.Context(), principal(user), projectID, days)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, report)
}
