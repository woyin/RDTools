package api

import (
	"encoding/json"
	"net/http"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

func (s *Server) registerMetricsPredictions(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/metrics/projects/{project_id}/anomalies", s.projectAnomalies)
	mux.HandleFunc("POST /api/v1/metrics/projects/{project_id}/anomalies/{anomaly_id}/acknowledge", s.anomalyDecision(false))
	mux.HandleFunc("POST /api/v1/metrics/projects/{project_id}/anomalies/{anomaly_id}/dismiss", s.anomalyDecision(true))
	mux.HandleFunc("GET /api/v1/metrics/projects/{project_id}/anomaly-thresholds", s.getAnomalyThresholds)
	mux.HandleFunc("PUT /api/v1/metrics/projects/{project_id}/anomaly-thresholds", s.putAnomalyThresholds)
	mux.HandleFunc("GET /api/v1/metrics/projects/{project_id}/delivery-prediction", s.metricsPrediction)
	mux.HandleFunc("POST /api/v1/metrics/projects/{project_id}/check-alerts", s.metricsPrediction)
	mux.HandleFunc("GET /api/v1/metrics/sprints/{sprint_id}/prediction", s.metricsPrediction)
}

// projectAnomalies reads persisted anomalies for a project. It never calls an
// external model: ai_status and ai_analysis are whatever the scan recorded.
func (s *Server) projectAnomalies(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	id := r.PathValue("project_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), id))
		return
	}
	days, problem := readQueryInt(r, "days", 30, 1, 365)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	kind := strings.TrimSpace(r.URL.Query().Get("type"))
	includeDismissed, problem := readQueryBool(r, "include_dismissed", false)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	items, err := s.store.ProjectAnomalies(r.Context(), principal(user), id, days, kind, includeDismissed)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, items)
}

// anomalyDecision acknowledges or dismisses one persisted anomaly.
func (s *Server) anomalyDecision(dismiss bool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user, ok := s.requireDraftUser(w, r)
		if !ok {
			return
		}
		project := r.PathValue("project_id")
		if !uuidPattern.MatchString(project) {
			writeFieldErrors(w, uuidField(pathLoc("project_id"), project))
			return
		}
		anomaly := r.PathValue("anomaly_id")
		if !uuidPattern.MatchString(anomaly) {
			writeFieldErrors(w, uuidField(pathLoc("anomaly_id"), anomaly))
			return
		}
		item, err := s.store.SetAnomalyDecision(r.Context(), principal(user), project, anomaly, dismiss)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		writeJSON(w, 200, item)
	}
}

// getAnomalyThresholds returns the merged project anomaly thresholds.
func (s *Server) getAnomalyThresholds(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	id := r.PathValue("project_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), id))
		return
	}
	thresholds, err := s.store.AnomalyThresholds(r.Context(), principal(user), id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"project_id": id, "thresholds": thresholds})
}

// putAnomalyThresholds stores project-level threshold overrides.
func (s *Server) putAnomalyThresholds(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	id := r.PathValue("project_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), id))
		return
	}
	var body struct {
		Thresholds map[string]map[string]any `json:"thresholds"`
	}
	raw := readBody(r)
	if json.Unmarshal(raw, &body) != nil || body.Thresholds == nil {
		writeFieldErrors(w, missingField("body", "thresholds"))
		return
	}
	thresholds, err := s.store.SetAnomalyThresholds(r.Context(), principal(user), id, store.AnomalyThresholds(body.Thresholds))
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"project_id": id, "thresholds": thresholds})
}

// metricsPrediction dispatches predictions after validating project scope and forecasting inputs.
func (s *Server) metricsPrediction(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	id, key := r.PathValue("project_id"), "project_id"
	kind := "delivery-prediction"
	if id == "" {
		id, key, kind = r.PathValue("sprint_id"), "sprint_id", "prediction"
	}
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc(key), id))
		return
	}
	var result map[string]any
	var err error
	switch {
	case r.Method == "POST":
		result, err = s.store.MetricAlerts(r.Context(), principal(user), id)
	default:
		result, err = s.store.MetricPrediction(r.Context(), principal(user), id, kind)
	}
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if r.Method == "GET" {
		raw, _ := json.Marshal(result)
		prompt := "请基于以下指标分析风险和提出行动建议。用中文回答。\n" + string(raw)
		field := "ai_analysis"
		needed := true
		if kind == "prediction" {
			field = "ai_recommendations"
			needed = result["remaining_items"].(int) > 0
		} else {
			needed = result["remaining_items"].(int) > 0
		}
		if needed {
			if client, clientErr := ai.NewClient(s.cfg.AI); clientErr == nil {
				if completion, callErr := client.ChatText(r.Context(), []ai.Message{{Role: "user", Content: prompt}}, 4096); callErr == nil {
					result[field] = completion.Content
				}
			}
		}
	}
	writeJSON(w, 200, result)
}
