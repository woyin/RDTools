package api

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestIntegrationsPG(t *testing.T) {
	h := wikiHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterIntegrationsRoutes(mux)
	h.Handler = mux
	ctx := context.Background()
	base := "/api/v1/integrations/"
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(ctx, `DELETE FROM integrations WHERE project_id=$1`, h.ProjectID); err != nil {
			t.Error(err)
		}
	})
	integration := wikiObject(t, h, "POST", base, map[string]any{"project_id": h.ProjectID, "integration_type": "github", "name": "GitHub", "config": map[string]any{"webhook_secret": "secret", "repo_url": "https://github.com/demo/project.git", "required_checks": []string{" build "}}}, 201)
	id, token := integration["id"].(string), integration["webhook_token"].(string)
	config := integration["config"].(map[string]any)
	if len(token) != 64 || config["webhook_secret"] != "***" || config["required_checks"].([]any)[0] != "build" {
		t.Fatal(integration)
	}
	if obj := wikiObject(t, h, "GET", base+id, nil, 200); obj["webhook_token"] != nil {
		t.Fatal(obj)
	}
	if obj := wikiObject(t, h, "POST", base+id+"/sync", nil, 200); obj["last_sync_at"] == nil {
		t.Fatal(obj)
	}
	list := customFieldsRequest(h, h.Token, "GET", base+"?project_id="+h.ProjectID, nil)
	if list.Code != 200 || !strings.Contains(list.Body.String(), id) || strings.Contains(list.Body.String(), token) {
		t.Fatal(list.Body.String())
	}
	result := wikiObject(t, h, "POST", base+"test-connection", map[string]any{"project_id": h.ProjectID, "integration_type": "jenkins", "config": map[string]any{"url": "http://127.0.0.1/"}}, 200)
	if result["success"] != false {
		t.Fatal(result)
	}
	events := customFieldsRequest(h, h.Token, "GET", base+id+"/events", nil)
	if events.Code != 200 || strings.TrimSpace(events.Body.String()) != "[]" {
		t.Fatal(events.Body.String())
	}
	hook := func(body string, signed bool, code int, want string) {
		t.Helper()
		request := httptest.NewRequest("POST", base+"webhooks/"+id+"/"+token, strings.NewReader(body))
		request.Header.Set("X-GitHub-Delivery", "receipt-1")
		request.Header.Set("X-GitHub-Event", "push")
		if signed {
			request.Header.Set("X-Hub-Signature-256", "sha256="+store.OutboundWebhookSignature("secret", []byte(body)))
		}
		response := httptest.NewRecorder()
		mux.ServeHTTP(response, request)
		if response.Code != code || !strings.Contains(response.Body.String(), want) {
			t.Fatalf("%d %s", response.Code, response.Body.String())
		}
	}
	payload := `{"repository":{"full_name":"demo/project"},"api_key":"private"}`
	hook(payload, false, 403, "Webhook 签名验证失败")
	hook(`{"repository":{"full_name":"demo/wrong"}}`, true, 403, "Webhook repository 不匹配")
	hook(payload, true, 200, `"duplicated":false`)
	hook(payload, true, 200, `"duplicated":true`)
	hook(`{"repository":{"full_name":"demo/project"},"api_key":"different"}`, true, 409, "Webhook delivery ID")
	var saved string
	if err := h.Pool.QueryRow(ctx, `SELECT payload FROM delivery_webhook_events WHERE integration_id=$1`, id).Scan(&saved); err != nil || strings.Contains(saved, "private") || !strings.Contains(saved, "[REDACTED]") {
		t.Fatalf("receipt redaction: %v %s", err, saved)
	}
	wikiObject(t, h, "PUT", base+id, map[string]any{"enabled": false}, 200)
	hook(payload, true, 400, "集成已禁用")
	wikiObject(t, h, "DELETE", base+id, nil, 204)
	wikiObject(t, h, "GET", base+id, nil, 404)
}
