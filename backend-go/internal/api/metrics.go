package api

import (
	"math"
	"net/http"
	"strings"
)

// RegisterMetricsRoutes registers project flow metrics, extended analytics and predictions under /api/v1/metrics.
func (s *Server) RegisterMetricsRoutes(mux *http.ServeMux) {
	s.registerMetricsExtended(mux)
	s.registerMetricsPredictions(mux)
	for _, kind := range []string{"cycle-time", "lead-time", "throughput", "wip", "bottlenecks", "dashboard"} {
		mux.HandleFunc("GET /api/v1/metrics/projects/{project_id}/"+kind, s.metricsProject)
	}
	mux.HandleFunc("GET /api/v1/metrics/work-items/{work_item_id}/cycle-time", s.metricsCycle)
}
func (s *Server) metricsCycle(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireDraftUser(w, r); !ok {
		return
	}
	id := r.PathValue("work_item_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("work_item_id"), id))
		return
	}
	hours, err := s.store.MetricCycleTime(r.Context(), id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	var days any
	if hours != nil && *hours != 0 {
		days = math.Round(*hours/24*10) / 10
	}
	writeJSON(w, 200, map[string]any{"work_item_id": id, "cycle_time_hours": hours, "cycle_time_days": days})
}

// metricsProject checks project access and builds the requested flow metric from validated query options.
func (s *Server) metricsProject(w http.ResponseWriter, r *http.Request) {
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
	kind := r.URL.Path[strings.LastIndex(r.URL.Path, "/")+1:]
	if kind == "throughput" {
		period := r.URL.Query().Get("period")
		if period != "" && period != "day" && period != "week" {
			writeFieldErrors(w, fieldError{Type: "string_pattern_mismatch", Loc: queryLoc("period"), Msg: "String should match pattern '^(day|week)$'", Input: period})
			return
		}
	}
	var result any
	var err error
	switch kind {
	case "cycle-time", "lead-time":
		result, err = s.store.MetricTimeStats(r.Context(), principal(user), id, kind, days)
	case "throughput":
		result, err = s.store.MetricThroughput(r.Context(), principal(user), id, days)
	case "wip":
		result, err = s.store.MetricWIP(r.Context(), principal(user), id)
	case "bottlenecks":
		result, err = s.store.MetricBottlenecks(r.Context(), principal(user), id)
	case "dashboard":
		out := map[string]any{"project_id": id, "period_days": days}
		for _, key := range []string{"cycle_time", "lead_time", "throughput", "wip", "bottlenecks"} {
			var v map[string]any
			switch key {
			case "cycle_time", "lead_time":
				v, err = s.store.MetricTimeStats(r.Context(), principal(user), id, strings.ReplaceAll(key, "_", "-"), days)
			case "throughput":
				v, err = s.store.MetricThroughput(r.Context(), principal(user), id, days)
			case "wip":
				v, err = s.store.MetricWIP(r.Context(), principal(user), id)
			case "bottlenecks":
				v, err = s.store.MetricBottlenecks(r.Context(), principal(user), id)
			}
			if err != nil {
				break
			}
			out[key] = v
		}
		result = out
	}
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, result)
}
