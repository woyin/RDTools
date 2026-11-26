package api

import (
	"encoding/json"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"net/http"
)

// RegisterAnalyticsRoutes registers project overview and AI insight endpoints under /api/v1/analytics/projects/{project_id}.
func (s *Server) RegisterAnalyticsRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/analytics/projects/{project_id}/overview", s.analyticsOverview)
	mux.HandleFunc("POST /api/v1/analytics/projects/{project_id}/ai-insights", s.analyticsOverview)
}
func (s *Server) analyticsOverview(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	id := r.PathValue("project_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), id))
		return
	}
	overview, err := s.store.AnalyticsOverview(r.Context(), principal(user), id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if r.Method == "GET" {
		writeJSON(w, 200, overview)
		return
	}
	client, err := ai.NewClient(s.cfg.AI)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	raw, _ := json.Marshal(overview)
	messages := []ai.Message{{Role: "user", Content: "请基于以下研发项目度量生成中文管理洞察，包含项目健康度、主要风险、需求-测试覆盖情况、缺陷风险、发布门禁建议和下一步行动。\n数据：" + string(raw)}}
	reservation, err := s.store.ReserveAIBudget(r.Context(), id, "assistant", messages, 4096, client.Model())
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	reservationID := ""
	var reservationPtr *string
	if reservation != nil {
		reservationID = reservation.ID
		reservationPtr = &reservationID
	}
	completion, err := client.ChatText(r.Context(), messages, 4096)
	if err != nil {
		if releaseErr := s.store.ReleaseAIBudget(r.Context(), reservationID); releaseErr != nil {
			s.writeAIError(w, releaseErr)
			return
		}
		s.writeAIError(w, err)
		return
	}
	if err = s.store.SettleAIBudget(r.Context(), reservationID, completion.Usage.TotalTokens, nil, false); err != nil {
		s.writeAIError(w, err)
		return
	}
	_, err = s.store.WriteAIUsage(r.Context(), store.AIUsageInput{ProjectID: id, UserID: &user.ID, TaskType: "analytics", FeatureID: "assistant", BudgetReservationID: reservationPtr, Provider: s.cfg.AI.DefaultProvider, Model: client.Model(), PromptTokens: completion.Usage.PromptTokens, CompletionTokens: completion.Usage.CompletionTokens, TotalTokens: completion.Usage.TotalTokens, MeasurementStatus: "measured", OutcomeStatus: "completed"})
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"project_id": id, "insights": completion.Content, "overview": overview})
}
