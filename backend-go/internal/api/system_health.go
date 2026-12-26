package api

import (
	"context"
	"math"
	"net/http"
	"strings"
	"time"

	"github.com/redis/go-redis/v9"
)

// RegisterSystemHealthRoutes registers the admin system health endpoint.
func (s *Server) RegisterSystemHealthRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/admin/system-health", s.adminSystemHealth)
}

// RedisProbe pings the events Redis URL and reports reachability plus latency.
// An empty URL means Redis is not configured, which counts as healthy.
func RedisProbe(ctx context.Context, url string) (bool, float64, bool) {
	if strings.TrimSpace(url) == "" {
		return true, 0, false
	}
	options, err := redis.ParseURL(url)
	if err != nil {
		return false, 0, true
	}
	client := redis.NewClient(options)
	defer client.Close()
	pingCtx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	started := time.Now()
	ok := client.Ping(pingCtx).Err() == nil
	return ok, math.Round(float64(time.Since(started).Microseconds())/10) / 100, true
}

// adminSystemHealth reports components, queue depth, the last scheduler tick and
// recent failed jobs. Administrator only.
func (s *Server) adminSystemHealth(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireAdmin(w, r); !ok {
		return
	}
	report, err := s.store.SystemHealth(r.Context())
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	ok, latency, configured := RedisProbe(r.Context(), s.cfg.EventsRedisURL)
	report.Components["redis"] = map[string]any{"ok": ok, "latency_ms": latency, "configured": configured}
	writeJSON(w, 200, report)
}
