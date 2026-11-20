package mcp

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestRegisteredPoliciesAndDefaultDenial(t *testing.T) {
	s := New(nil, Options{})
	if len(s.tools) != 103 || len(s.policies) != len(s.tools) {
		t.Fatalf("tools=%d policies=%d", len(s.tools), len(s.policies))
	}
	for name := range s.tools {
		if _, ok := s.policies[name]; !ok {
			t.Errorf("missing policy for %s", name)
		}
	}
	s.RegisterPolicy("policy_only", ToolPolicy{Resource: "projects", Action: "view"})
	if _, err := s.call(t.Context(), Identity{}, "policy_only", nil); err == nil || !strings.Contains(err.Error(), "未知") {
		t.Fatalf("policy-only denial: %v", err)
	}
	if _, err := s.call(t.Context(), Identity{}, "list_projects", nil); err == nil || !strings.Contains(err.Error(), "未认证") {
		t.Fatalf("anonymous denial: %v", err)
	}
	ran := false
	s.RegisterTool(Tool{Name: "unregistered", Run: func(context.Context, Identity, Arguments) (string, error) { ran = true; return "", nil }})
	if _, err := s.call(t.Context(), Identity{}, "unregistered", nil); err == nil || !strings.Contains(err.Error(), "未登记") || ran {
		t.Fatalf("denial: %v ran=%v", err, ran)
	}
	for _, raw := range []string{"null", "[null]", "[1]", "{}", "[\"x\",false]"} {
		if _, err := parseScope(raw); err == nil {
			t.Errorf("accepted %s", raw)
		}
	}
}

func TestStdioAndHTTP(t *testing.T) {
	const init = `{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05"}}`
	const notify = `{"jsonrpc":"2.0","method":"notifications/initialized"}`
	const list = `{"jsonrpc":"2.0","id":2,"method":"tools/list"}`
	s := New(nil, Options{})
	var output bytes.Buffer
	if err := s.ServeStdio(t.Context(), strings.NewReader(init+"\n"+notify+"\n"+list), &output, Identity{}); err != nil {
		t.Fatal(err)
	}
	dec := json.NewDecoder(&output)
	var first, second response
	if err := dec.Decode(&first); err != nil {
		t.Fatal(err)
	}
	if err := dec.Decode(&second); err != nil {
		t.Fatal(err)
	}
	if string(first.ID) != "1" || string(second.ID) != "2" || dec.More() {
		t.Fatalf("incorrect stdio responses: %+v %+v", first, second)
	}
	mux := http.NewServeMux()
	s.RegisterMCPRoutes(mux)
	post := func(body, id string) *httptest.ResponseRecorder {
		t.Helper()
		req := httptest.NewRequest(http.MethodPost, "/mcp/mcp", strings.NewReader(body))
		req.Header.Set("Mcp-Session-Id", id)
		w := httptest.NewRecorder()
		mux.ServeHTTP(w, req)
		return w
	}
	w := post(init, "")
	id := w.Header().Get("Mcp-Session-Id")
	if w.Code != 200 || id == "" {
		t.Fatalf("initialize %d %s", w.Code, w.Body)
	}
	if w = post(notify, id); w.Code != 202 {
		t.Fatalf("notification %d", w.Code)
	}
	if w = post(list, id); w.Code != 200 || !strings.Contains(w.Body.String(), "bulk_transition_work_items") {
		t.Fatalf("tools/list %d %s", w.Code, w.Body)
	}
	req := httptest.NewRequest(http.MethodDelete, "/mcp/mcp", nil)
	req.Header.Set("Mcp-Session-Id", id)
	w = httptest.NewRecorder()
	mux.ServeHTTP(w, req)
	if w.Code != 200 || post(list, id).Code != 404 {
		t.Fatalf("delete session %d", w.Code)
	}
	protected := http.NewServeMux()
	New(nil, Options{RequireAuth: true}).RegisterMCPRoutes(protected)
	w = httptest.NewRecorder()
	protected.ServeHTTP(w, httptest.NewRequest(http.MethodPost, "/mcp", strings.NewReader(init)))
	if w.Code != 401 {
		t.Fatalf("missing auth %d", w.Code)
	}
}

func TestLegacySSE(t *testing.T) {
	mux := http.NewServeMux()
	New(nil, Options{}).RegisterMCPRoutes(mux)
	server := httptest.NewServer(mux)
	defer server.Close()
	ctx, cancel := context.WithTimeout(t.Context(), 3*time.Second)
	defer cancel()
	req, _ := http.NewRequestWithContext(ctx, http.MethodGet, server.URL+"/sse/sse", nil)
	event, err := server.Client().Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer event.Body.Close()
	scanner := bufio.NewScanner(event.Body)
	for _, want := range []string{"event: endpoint", "data: /sse/messages/?session_id=", ""} {
		if !scanner.Scan() || !strings.HasPrefix(scanner.Text(), want) {
			t.Fatalf("want %q got %q: %v", want, scanner.Text(), scanner.Err())
		}
		if want == "data: /sse/messages/?session_id=" {
			req, _ = http.NewRequestWithContext(ctx, http.MethodPost, server.URL+strings.TrimPrefix(scanner.Text(), "data: "), strings.NewReader(`{"jsonrpc":"2.0","id":9,"method":"ping"}`))
		}
	}
	accepted, err := server.Client().Do(req)
	if err != nil {
		t.Fatal(err)
	}
	_, _ = io.Copy(io.Discard, accepted.Body)
	accepted.Body.Close()
	if accepted.StatusCode != 202 {
		t.Fatalf("post %d", accepted.StatusCode)
	}
	if !scanner.Scan() || scanner.Text() != "event: message" || !scanner.Scan() || !strings.Contains(scanner.Text(), `"id":9`) {
		t.Fatalf("event response %q, %v", scanner.Text(), scanner.Err())
	}
}
