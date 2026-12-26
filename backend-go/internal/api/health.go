package api

import (
	"context"
	"math"
	"net/http"
	"os"
	"time"
)

type healthResponse struct {
	Status        string         `json:"status"`
	UptimeSeconds float64        `json:"uptime_seconds"`
	Components    map[string]any `json:"components"`
	Timestamp     string         `json:"timestamp"`
}

func (s *Server) healthz(w http.ResponseWriter, _ *http.Request) {
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write([]byte("ok\n"))
}

// dependencyComponents probes the database, Redis and the durable queue. The
// returned status is "degraded" when any of them is unhealthy.
func (s *Server) dependencyComponents(ctx context.Context) (map[string]any, string) {
	components := map[string]any{}
	status := "ok"
	dbOK, dbLatency := false, 0.0
	if s.store != nil {
		dbOK, dbLatency = s.store.DatabaseProbe(ctx)
	}
	components["database"] = map[string]any{"ok": dbOK, "latency_ms": dbLatency}
	if !dbOK {
		status = "degraded"
	}
	redisOK, redisLatency, configured := RedisProbe(ctx, s.cfg.EventsRedisURL)
	components["redis"] = map[string]any{"ok": redisOK, "latency_ms": redisLatency, "configured": configured}
	if !redisOK {
		status = "degraded"
	}
	queue := map[string]any{"ok": false, "oldest_pending_seconds": 0.0, "leased_timeout_count": 0, "failure_rate_1h": 0.0}
	if s.store != nil {
		if health, err := s.store.QueueHealth(ctx); err == nil {
			queue = map[string]any{
				"ok":                     health.OK,
				"oldest_pending_seconds": health.OldestPendingSeconds,
				"leased_timeout_count":   health.LeasedTimeoutCount,
				"failure_rate_1h":        health.FailureRate1h,
			}
			if !health.OK {
				status = "degraded"
			}
		}
	}
	components["queue"] = queue
	return components, status
}

func (s *Server) healthData(ctx context.Context, checkDB bool) healthResponse {
	components := map[string]any{}
	status := "ok"
	if checkDB {
		components, status = s.dependencyComponents(ctx)
	}
	return healthResponse{Status: status, UptimeSeconds: math.Round(time.Since(s.startedAt).Seconds()*100) / 100, Components: components, Timestamp: time.Now().UTC().Format("2006-01-02T15:04:05Z07:00")}
}

func (s *Server) readiness(w http.ResponseWriter, r *http.Request) {
	data := s.healthData(r.Context(), true)
	code := http.StatusOK
	if data.Status != "ok" {
		code = http.StatusServiceUnavailable
	}
	writeJSON(w, code, data)
}

func (s *Server) enhancedHealth(w http.ResponseWriter, r *http.Request) {
	data := s.healthData(r.Context(), s.cfg.HealthCheckDB)
	writeJSON(w, 200, struct {
		healthResponse
		Version string `json:"version"`
	}{data, s.cfg.AppVersion})
}
func (s *Server) liveness(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, 200, map[string]string{"status": "ok"})
}

func (s *Server) version(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]string{"commit": s.cfg.BuildCommit})
}

func commitFromEnv() string {
	if value := os.Getenv("RDTOOLS_BUILD_COMMIT"); value != "" {
		return value
	}
	return "unknown"
}
