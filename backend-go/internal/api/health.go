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

func (s *Server) healthData(ctx context.Context, checkDB bool) healthResponse {
	components := map[string]any{}
	status := "ok"
	if checkDB {
		started := time.Now()
		healthy := "healthy"
		if err := s.store.Ping(ctx); err != nil {
			status = "degraded"
			healthy = "unhealthy"
		}
		components["database"] = map[string]any{"status": healthy, "response_time_ms": math.Round(float64(time.Since(started).Microseconds())/10) / 100}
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
