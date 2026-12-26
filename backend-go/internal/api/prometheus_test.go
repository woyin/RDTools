package api

import (
	"github.com/woyin/RDTools/backend-go/internal/config"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestPrometheusEndpoint(t *testing.T) {
	for _, enabled := range []bool{true, false} {
		server := New(config.Config{MetricsEnabled: enabled}, nil)
		handler := server.Handler()
		for _, path := range []string{"/health/liveness", "/missing-route"} {
			handler.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest("GET", path, nil))
		}
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, httptest.NewRequest("GET", "/metrics", nil))
		if !enabled {
			if response.Code != 404 || response.Body.String() != "Metrics collection is disabled" {
				t.Fatalf("disabled: %d %s", response.Code, response.Body.String())
			}
			continue
		}
		if response.Code != 200 || response.Header().Get("Content-Type") != "text/plain; version=0.0.4; charset=utf-8" {
			t.Fatalf("enabled: %d %#v", response.Code, response.Header())
		}
		for _, expected := range []string{"# TYPE process_uptime_seconds gauge", "# TYPE ai_tokens_total counter", `http_requests_total{endpoint="/health/liveness",method="GET",status="200"} 1`, `http_errors_total{endpoint="/missing-route",method="GET",status="404"} 1`, `http_request_duration_seconds_bucket{endpoint="/health/liveness",le="+Inf",method="GET"} 1`, "# TYPE execution_jobs_pending gauge", "execution_jobs_pending 0", "# TYPE execution_jobs_oldest_pending_seconds gauge", "# TYPE execution_job_failures_total counter", "# TYPE redis_up gauge", "redis_up 1", "# TYPE db_response_seconds gauge"} {
			if !strings.Contains(response.Body.String(), expected) {
				t.Fatalf("missing %q: %s", expected, response.Body.String())
			}
		}
	}
}

func TestMetricsWriterFlush(t *testing.T) {
	response := httptest.NewRecorder()
	writer := &metricsWriter{ResponseWriter: response}
	writer.Flush()
	if !response.Flushed || writer.status != 200 {
		t.Fatalf("flush forwarding failed: status=%d flushed=%v", writer.status, response.Flushed)
	}
}
