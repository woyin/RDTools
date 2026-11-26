package api

import (
	"fmt"
	"net/http"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

type metricKey struct{ method, endpoint, status string }
type requestMetric struct {
	count   int
	sum     float64
	buckets [12]int
}
type prometheusMetrics struct {
	mu        sync.Mutex
	active    int
	requests  map[metricKey]int
	durations map[metricKey]*requestMetric
}

var durationBuckets = []float64{.005, .01, .025, .05, .1, .25, .5, 1, 2.5, 5, 10}

type metricsWriter struct {
	http.ResponseWriter
	status int
}

// Unwrap returns the underlying writer for http.ResponseController.
func (w *metricsWriter) Unwrap() http.ResponseWriter { return w.ResponseWriter }

// Flush records an implicit OK status when needed and flushes the underlying response.
func (w *metricsWriter) Flush() {
	if w.status == 0 {
		w.WriteHeader(http.StatusOK)
	}
	_ = http.NewResponseController(w.ResponseWriter).Flush()
}

// WriteHeader forwards the status and records the first final status for metrics.
func (w *metricsWriter) WriteHeader(status int) {
	if status >= 100 && status < 200 {
		w.ResponseWriter.WriteHeader(status)
		return
	}
	if w.status == 0 {
		w.status = status
		w.ResponseWriter.WriteHeader(status)
	}
}

// Write records an implicit OK status when needed and forwards the response body.
func (w *metricsWriter) Write(body []byte) (int, error) {
	if w.status == 0 {
		w.WriteHeader(200)
	}
	return w.ResponseWriter.Write(body)
}
func (m *prometheusMetrics) wrap(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		m.mu.Lock()
		m.active++
		m.mu.Unlock()
		defer func() { m.mu.Lock(); m.active--; m.mu.Unlock() }()
		response := &metricsWriter{ResponseWriter: w}
		next.ServeHTTP(response, r)
		status := response.status
		if status == 0 {
			status = 200
		}
		endpoint := r.Pattern
		if _, tail, ok := strings.Cut(endpoint, " "); ok {
			endpoint = tail
		}
		if endpoint == "" {
			endpoint = r.URL.Path
		}
		key := metricKey{r.Method, endpoint, strconv.Itoa(status)}
		duration := time.Since(start).Seconds()
		m.mu.Lock()
		defer m.mu.Unlock()
		if m.requests == nil {
			m.requests = map[metricKey]int{}
			m.durations = map[metricKey]*requestMetric{}
		}
		m.requests[key]++
		key.status = ""
		sample := m.durations[key]
		if sample == nil {
			sample = &requestMetric{}
			m.durations[key] = sample
		}
		sample.count++
		sample.sum += duration
		for i, bound := range durationBuckets {
			if duration <= bound {
				sample.buckets[i]++
			}
		}
		sample.buckets[11]++
	})
}

var metricDefinitions = map[string][2]string{
	"active_connections": {"gauge", "Number of active client connections"}, "http_requests_total": {"counter", "Total number of HTTP requests received"}, "http_errors_total": {"counter", "Total number of HTTP error responses (4xx and 5xx)"}, "http_request_duration_seconds": {"histogram", "HTTP request duration in seconds"}, "http_request_size_bytes": {"histogram", "HTTP request body size in bytes"}, "http_response_size_bytes": {"histogram", "HTTP response body size in bytes"}, "unhandled_exceptions_total": {"counter", "Total number of unhandled exceptions"}, "db_slow_queries_total": {"counter", "Total number of slow database queries"}, "db_query_duration_seconds": {"histogram", "Database query duration in seconds"}, "ai_requests_total": {"counter", "Total number of AI provider requests"}, "ai_request_duration_seconds": {"histogram", "AI provider request duration in seconds"}, "ai_tokens_total": {"counter", "Total number of tokens consumed by AI providers"}}

func metricLabels(key metricKey, extra string) string {
	labels := "endpoint=" + strconv.Quote(key.endpoint)
	if extra != "" {
		labels += "," + extra
	}
	labels += ",method=" + strconv.Quote(key.method)
	if key.status != "" {
		labels += ",status=" + strconv.Quote(key.status)
	}
	return "{" + labels + "}"
}
func (s *Server) prometheusEndpoint(w http.ResponseWriter, r *http.Request) {
	if !s.cfg.MetricsEnabled {
		w.Header().Set("Content-Type", "text/plain; charset=utf-8")
		w.WriteHeader(404)
		fmt.Fprint(w, "Metrics collection is disabled")
		return
	}
	w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
	m := &s.metrics
	m.mu.Lock()
	defer m.mu.Unlock()
	fmt.Fprintf(w, "# HELP process_uptime_seconds Process uptime in seconds\n# TYPE process_uptime_seconds gauge\nprocess_uptime_seconds %.3f\n\n", time.Since(s.startedAt).Seconds())
	names := []string{}
	for name := range metricDefinitions {
		names = append(names, name)
	}
	sort.Strings(names)
	keys := []metricKey{}
	for key := range m.requests {
		keys = append(keys, key)
	}
	sort.Slice(keys, func(i, j int) bool { return fmt.Sprint(keys[i]) < fmt.Sprint(keys[j]) })
	for _, name := range names {
		definition := metricDefinitions[name]
		fmt.Fprintf(w, "# HELP %s %s\n# TYPE %s %s\n", name, definition[1], name, definition[0])
		switch name {
		case "active_connections":
			fmt.Fprintf(w, "active_connections %d\n", m.active)
		case "http_requests_total", "http_errors_total":
			for _, key := range keys {
				if name == "http_errors_total" && key.status < "400" {
					continue
				}
				fmt.Fprintf(w, "%s%s %d\n", name, metricLabels(key, ""), m.requests[key])
			}
		case "http_request_duration_seconds":
			seen := map[metricKey]bool{}
			for _, key := range keys {
				key.status = ""
				if seen[key] {
					continue
				}
				seen[key] = true
				sample := m.durations[key]
				for i, bound := range durationBuckets {
					fmt.Fprintf(w, "%s_bucket%s %d\n", name, metricLabels(key, "le="+strconv.Quote(strconv.FormatFloat(bound, 'f', -1, 64))), sample.buckets[i])
				}
				fmt.Fprintf(w, "%s_bucket%s %d\n%s_sum%s %g\n%s_count%s %d\n", name, metricLabels(key, `le="+Inf"`), sample.count, name, metricLabels(key, ""), sample.sum, name, metricLabels(key, ""), sample.count)
			}
		}
		fmt.Fprintln(w)
	}
}
