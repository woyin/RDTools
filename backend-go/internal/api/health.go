package api

import (
	"net/http"
	"os"
	"time"
)

type healthResponse struct {
	Status        string            `json:"status"`
	UptimeSeconds float64           `json:"uptime_seconds"`
	Components    map[string]any    `json:"components"`
	Timestamp     string            `json:"timestamp"`
}

func (s *Server) healthz(w http.ResponseWriter, _ *http.Request) {
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write([]byte("ok\n"))
}

func (s *Server) readiness(w http.ResponseWriter, r *http.Request) {
	components := map[string]any{}
	status := "ok"
	code := http.StatusOK
	started := time.Now()
	if err := s.store.Ping(r.Context()); err != nil {
		status = "degraded"
		code = http.StatusServiceUnavailable
		components["database"] = map[string]any{"status": "unhealthy", "response_time_ms": float64(time.Since(started).Microseconds()) / 1000.0}
	} else {
		components["database"] = map[string]any{"status": "healthy", "response_time_ms": float64(time.Since(started).Microseconds()) / 1000.0}
	}
	writeJSON(w, code, healthResponse{
		Status:        status,
		UptimeSeconds: time.Since(s.startedAt).Seconds(),
		Components:    components,
		Timestamp:     time.Now().UTC().Format("2006-01-02T15:04:05Z07:00"),
	})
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
