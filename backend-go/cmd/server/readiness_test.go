package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestCheckReadiness(t *testing.T) {
	for _, status := range []int{200, 503, 302} {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.URL.Path != "/health/readiness" {
				t.Error(r.URL.Path)
			}
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(status)
		}))
		err := checkReadiness(strings.TrimPrefix(server.URL, "http://"))
		server.Close()
		if (err == nil) != (status == 200) {
			t.Fatalf("status=%d err=%v", status, err)
		}
	}
}
