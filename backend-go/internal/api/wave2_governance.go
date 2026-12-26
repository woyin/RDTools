package api

import (
	"encoding/json"
	"errors"
	"net/http"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterWave2GovernanceRoutes registers G4 capacity, G5 kanban SLE/WIP,
// G6 portfolio AI policy, and E4 IM interactive card callback endpoints.
func (s *Server) RegisterWave2GovernanceRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/ai-governance/projects/{project_id}/capacity-summary", s.getProjectCapacitySummary)
	mux.HandleFunc("PATCH /api/v1/ai-governance/capacities/{capacity_id}/review-hours", s.updateCapacityReviewHours)
	mux.HandleFunc("GET /api/v1/ai-governance/kanban/boards/{board_id}/sle", s.getKanbanSLEMetrics)
	mux.HandleFunc("PUT /api/v1/ai-governance/kanban/boards/{board_id}/sle", s.updateKanbanBoardSLE)
	mux.HandleFunc("PATCH /api/v1/ai-governance/kanban/columns/{column_id}/wip", s.updateKanbanColumnWIPHard)
	mux.HandleFunc("GET /api/v1/ai-governance/portfolios/{portfolio_id}/policy", s.getPortfolioAIPolicy)
	mux.HandleFunc("PUT /api/v1/ai-governance/portfolios/{portfolio_id}/policy", s.upsertPortfolioAIPolicy)
	mux.HandleFunc("POST /api/v1/im-callbacks/{platform}", s.handleIMCallback)
	mux.HandleFunc("GET /api/v1/im-callbacks", s.listIMCallbacks)
}

func (s *Server) getProjectCapacitySummary(w http.ResponseWriter, r *http.Request) {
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
	summary, err := s.store.GetProjectCapacitySummary(r.Context(), projectID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, summary)
}

func (s *Server) updateCapacityReviewHours(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireUser(w, r); !ok {
		return
	}
	capacityID := r.PathValue("capacity_id")
	if !uuidPattern.MatchString(capacityID) {
		writeFieldErrors(w, uuidField(pathLoc("capacity_id"), capacityID))
		return
	}
	var body struct {
		ReviewHours       float64 `json:"review_hours_per_day"`
		VerificationHours float64 `json:"verification_hours_per_day"`
	}
	if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if err := s.store.UpdateCapacityReviewHours(r.Context(), capacityID, body.ReviewHours, body.VerificationHours); err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeDetail(w, http.StatusNotFound, "容量记录不存在", nil)
			return
		}
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"status": "ok", "capacity_id": capacityID})
}

// authorizeBoardGovernance resolves the parent project from the stored board or column.
func (s *Server) authorizeBoardGovernance(w http.ResponseWriter, r *http.Request, user store.User, id string, column bool, action string) bool {
	projectID, err := s.store.KanbanGovernanceProject(r.Context(), id, column)
	if err != nil {
		s.writeKanbanError(w, err)
		return false
	}
	return s.authorizeKanbanProject(w, r, user, projectID, action)
}

func (s *Server) getKanbanSLEMetrics(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	boardID := r.PathValue("board_id")
	if !uuidPattern.MatchString(boardID) {
		writeFieldErrors(w, uuidField(pathLoc("board_id"), boardID))
		return
	}
	if !s.authorizeBoardGovernance(w, r, user, boardID, false, authz.ActionView) {
		return
	}
	metrics, err := s.store.GetKanbanSLEMetrics(r.Context(), boardID)
	if err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeDetail(w, http.StatusNotFound, "看板不存在", nil)
			return
		}
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, metrics)
}

func (s *Server) updateKanbanBoardSLE(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	boardID := r.PathValue("board_id")
	if !uuidPattern.MatchString(boardID) {
		writeFieldErrors(w, uuidField(pathLoc("board_id"), boardID))
		return
	}
	if !s.authorizeBoardGovernance(w, r, user, boardID, false, authz.ActionEdit) {
		return
	}
	var body struct {
		SLEDays       *int `json:"sle_days"`
		SLEPercentile int  `json:"sle_percentile"`
	}
	if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if err := s.store.UpdateKanbanBoardSLE(r.Context(), boardID, body.SLEDays, body.SLEPercentile); err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeDetail(w, http.StatusNotFound, "看板不存在", nil)
			return
		}
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"status": "ok", "board_id": boardID})
}

func (s *Server) updateKanbanColumnWIPHard(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	columnID := r.PathValue("column_id")
	if !uuidPattern.MatchString(columnID) {
		writeFieldErrors(w, uuidField(pathLoc("column_id"), columnID))
		return
	}
	if !s.authorizeBoardGovernance(w, r, user, columnID, true, authz.ActionEdit) {
		return
	}
	var body struct {
		WIPLimit       *int `json:"wip_limit"`
		EnforceWIPHard bool `json:"enforce_wip_hard"`
	}
	if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if err := s.store.UpdateKanbanColumnWIPHard(r.Context(), columnID, body.WIPLimit, body.EnforceWIPHard); err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeDetail(w, http.StatusNotFound, "看板列不存在", nil)
			return
		}
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"status": "ok", "column_id": columnID})
}

func (s *Server) getPortfolioAIPolicy(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireUser(w, r); !ok {
		return
	}
	portfolioID := r.PathValue("portfolio_id")
	if !uuidPattern.MatchString(portfolioID) {
		writeFieldErrors(w, uuidField(pathLoc("portfolio_id"), portfolioID))
		return
	}
	policy, err := s.store.GetPortfolioAIPolicy(r.Context(), portfolioID)
	if err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeDetail(w, http.StatusNotFound, "项目群不存在", nil)
			return
		}
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, policy)
}

func (s *Server) upsertPortfolioAIPolicy(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	portfolioID := r.PathValue("portfolio_id")
	if !uuidPattern.MatchString(portfolioID) {
		writeFieldErrors(w, uuidField(pathLoc("portfolio_id"), portfolioID))
		return
	}
	var policy store.PortfolioAIPolicy
	if err := json.NewDecoder(r.Body).Decode(&policy); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	policy.PortfolioID = portfolioID
	saved, err := s.store.UpsertPortfolioAIPolicy(r.Context(), policy, user.ID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, saved)
}

func (s *Server) handleIMCallback(w http.ResponseWriter, r *http.Request) {
	platform := strings.ToLower(strings.TrimSpace(r.PathValue("platform")))
	if platform == "" {
		writeDetail(w, http.StatusBadRequest, "缺少平台标识", nil)
		return
	}
	var body struct {
		IntegrationID   *string        `json:"integration_id"`
		IdempotencyKey  string         `json:"idempotency_key"`
		ActionType      string         `json:"action_type"`
		EntityType      string         `json:"entity_type"`
		EntityID        string         `json:"entity_id"`
		ActorExternalID string         `json:"actor_external_id"`
		Payload         map[string]any `json:"payload"`
	}
	if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if strings.TrimSpace(body.IdempotencyKey) == "" || strings.TrimSpace(body.ActionType) == "" {
		writeDetail(w, http.StatusUnprocessableEntity, "idempotency_key 与 action_type 必填", nil)
		return
	}
	ev, created, err := s.store.RecordIMCallbackEvent(r.Context(), store.IMCallbackEvent{
		IntegrationID:   body.IntegrationID,
		Platform:        platform,
		IdempotencyKey:  body.IdempotencyKey,
		ActionType:      body.ActionType,
		EntityType:      body.EntityType,
		EntityID:        body.EntityID,
		ActorExternalID: body.ActorExternalID,
		Payload:         body.Payload,
		Status:          "processed",
		ResultMessage:   "已接收并执行 " + body.ActionType,
	})
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	status := http.StatusOK
	if created {
		status = http.StatusCreated
	}
	writeJSON(w, status, map[string]any{"event": ev, "created": created})
}

func (s *Server) listIMCallbacks(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireUser(w, r); !ok {
		return
	}
	limit, problem := readQueryInt(r, "limit", 50, 1, 200)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	items, err := s.store.ListIMCallbackEvents(r.Context(), limit)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, items)
}
