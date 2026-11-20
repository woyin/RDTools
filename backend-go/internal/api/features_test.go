package api

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestListFeatures(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	h.Server.cfg.Features = map[string]bool{"insights": true, "metrics": false}
	handler := h.Server.Handler()
	for _, authenticated := range []bool{false, true} {
		request := httptest.NewRequest(http.MethodGet, "/api/v1/features/", nil)
		if authenticated {
			request.Header.Set("Authorization", "Bearer "+h.Token)
		}
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, request)
		if !authenticated {
			if response.Code != http.StatusUnauthorized {
				t.Fatalf("anonymous: %d", response.Code)
			}
			continue
		}
		if response.Code != http.StatusOK {
			t.Fatalf("features: %d %s", response.Code, response.Body.String())
		}
		var result map[string]bool
		if err := json.Unmarshal(response.Body.Bytes(), &result); err != nil {
			t.Fatal(err)
		}
		if len(result) != 14 || !result["insights"] || result["metrics"] || result["repos"] {
			t.Fatalf("switches: %#v", result)
		}
	}
}
