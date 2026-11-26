package api

import (
	"net/http"
	"strings"
)

func (s *Server) registerMetricsExtended(mux *http.ServeMux) {
	for _, kind := range []string{"dora", "quality-trends", "ai-efficiency", "git-metrics", "cicd-metrics", "velocity-trend"} {
		mux.HandleFunc("GET /api/v1/metrics/projects/{project_id}/"+kind, s.metricsExtended)
	}
	for _, kind := range []string{"velocity", "burndown"} {
		mux.HandleFunc("GET /api/v1/metrics/sprints/{sprint_id}/"+kind, s.metricsExtended)
	}
	mux.HandleFunc("GET /api/v1/metrics/teams/{team_id}/health", s.metricsExtended)
	mux.HandleFunc("GET /api/v1/metrics/work-items/{work_item_id}/flow-stages", s.metricsExtended)
}

// metricsExtended dispatches extended metrics after validating project and metric-specific query parameters.
func (s *Server) metricsExtended(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	id, key := "", ""
	for _, k := range []string{"project_id", "sprint_id", "team_id", "work_item_id"} {
		if v := r.PathValue(k); v != "" {
			id, key = v, k
			break
		}
	}
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc(key), id))
		return
	}
	kind := r.URL.Path[strings.LastIndex(r.URL.Path, "/")+1:]
	defaultDays := 30
	if kind == "dora" || kind == "quality-trends" || kind == "ai-efficiency" {
		defaultDays = 90
	}
	days, problem := readQueryInt(r, "days", defaultDays, 1, 365)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	var result any
	var err error
	switch kind {
	case "git-metrics", "cicd-metrics":
		result, err = s.store.MetricIntegrations(r.Context(), principal(user), id, kind, days)
	case "dora":
		result, err = s.store.MetricDORA(r.Context(), principal(user), id, days)
	case "quality-trends":
		result, err = s.store.MetricQuality(r.Context(), principal(user), id, days)
	case "ai-efficiency":
		result, err = s.store.MetricAIEfficiency(r.Context(), principal(user), id, days)
	case "velocity", "burndown":
		result, err = s.store.MetricSprint(r.Context(), id, kind)
	case "velocity-trend":
		var count int
		count, problem = readQueryInt(r, "sprints", 6, 1, 20)
		if problem != nil {
			writeFieldErrors(w, *problem)
			return
		}
		result, err = s.store.MetricVelocityTrend(r.Context(), principal(user), id, count)
	case "health":
		result, err = s.store.MetricTeamHealth(r.Context(), id)
	case "flow-stages":
		result, err = s.store.MetricFlowStages(r.Context(), id)
	}
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, result)
}
