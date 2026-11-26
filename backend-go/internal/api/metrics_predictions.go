package api

import (
	"encoding/json"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"net/http"
)

func (s *Server) registerMetricsPredictions(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/metrics/projects/{project_id}/anomalies", s.metricsPrediction)
	mux.HandleFunc("GET /api/v1/metrics/projects/{project_id}/delivery-prediction", s.metricsPrediction)
	mux.HandleFunc("POST /api/v1/metrics/projects/{project_id}/check-alerts", s.metricsPrediction)
	mux.HandleFunc("GET /api/v1/metrics/sprints/{sprint_id}/prediction", s.metricsPrediction)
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
	case r.URL.Path[len(r.URL.Path)-9:] == "anomalies":
		kind = "anomalies"
		result, err = s.store.MetricAnomalies(r.Context(), principal(user), id)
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
		if kind == "anomalies" {
			needed = result["anomaly_count"].(int) > 0
			prompt = "分析以下开发指标异常并以JSON返回root_causes、recommendations、priority_actions：\n" + string(raw)
		} else if kind == "prediction" {
			field = "ai_recommendations"
			needed = result["remaining_items"].(int) > 0
		} else {
			needed = result["remaining_items"].(int) > 0
		}
		if needed {
			if client, clientErr := ai.NewClient(s.cfg.AI); clientErr == nil {
				chat := client.ChatText
				if kind == "anomalies" {
					chat = client.ChatCompletion
				}
				completion, callErr := chat(r.Context(), []ai.Message{{Role: "user", Content: prompt}}, 4096)
				if callErr == nil {
					if kind == "anomalies" {
						var parsed any
						if json.Unmarshal([]byte(completion.Content), &parsed) == nil {
							result[field] = parsed
						}
					} else {
						result[field] = completion.Content
					}
				}
			}
		}
	}
	writeJSON(w, 200, result)
}
