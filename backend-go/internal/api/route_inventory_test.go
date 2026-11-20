package api

import (
	"encoding/json"
	"github.com/woyin/RDTools/backend-go/internal/config"
	"net/http/httptest"
	"os"
	"regexp"
	"testing"
)

// Opt-in contract inventory. This checks actual ServeMux dispatch without
// credentials; it does not treat a registered pattern as behavior acceptance.
func TestRouteDispatchInventory(t *testing.T) {
	output := os.Getenv("RDTOOLS_ROUTE_INVENTORY_OUTPUT")
	if output == "" {
		t.Skip("set RDTOOLS_ROUTE_INVENTORY_OUTPUT to write the dispatch inventory")
	}
	reference, err := os.ReadFile("../../../docs/plans/2026-11-18-full-go/http-mounted.json")
	if err != nil {
		t.Fatal(err)
	}
	var routes []struct {
		Method string `json:"method"`
		Path   string `json:"path"`
	}
	if err := json.Unmarshal(reference, &routes); err != nil {
		t.Fatal(err)
	}
	handler := New(config.Config{}, nil).Handler()
	parameter := regexp.MustCompile(`\{[^}]+\}`)
	type record struct {
		Method     string `json:"method"`
		Path       string `json:"path"`
		Pattern    string `json:"go_pattern"`
		Status     int    `json:"probe_status"`
		ProbePanic bool   `json:"no_database_probe_panic"`
		State      string `json:"state"`
	}
	records := make([]record, 0, len(routes))
	matched, missing := 0, 0
	for _, route := range routes {
		request := httptest.NewRequest(route.Method, parameter.ReplaceAllString(route.Path, "11111111-1111-4111-8111-111111111111"), nil)
		response := httptest.NewRecorder()
		panicked := false
		func() {
			defer func() {
				if recover() != nil {
					panicked = true
				}
			}()
			handler.ServeHTTP(response, request)
		}()
		state := "missing"
		if request.Pattern != "" {
			state = "dispatch_found_behavior_pending"
			matched++
		} else {
			missing++
		}
		if panicked {
			state = "dispatch_found_requires_database_probe"
		}
		records = append(records, record{route.Method, route.Path, request.Pattern, response.Code, panicked, state})
	}
	data, err := json.MarshalIndent(records, "", "  ")
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(output, append(data, '\n'), 0600); err != nil {
		t.Fatal(err)
	}
	t.Logf("reference entries=%d dispatch patterns found=%d missing=%d; wildcard semantic expansion and all behavior remain separate checks", len(routes), matched, missing)
}
