package api

import (
	"context"
	"net/http"
	"strings"
	"testing"
)

func TestOutboundWebhooksPG(t *testing.T) {
	h := wikiHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterOutboundWebhooksRoutes(mux)
	h.Handler = mux
	ctx := context.Background()
	base := "/api/v1/outbound-webhooks/"
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(ctx, `DELETE FROM webhook_delivery_logs WHERE webhook_id IN (SELECT id FROM outbound_webhooks WHERE project_id=$1)`, h.ProjectID); err != nil {
			t.Error(err)
		}
		if _, err := h.Pool.Exec(ctx, `DELETE FROM outbound_webhooks WHERE project_id=$1`, h.ProjectID); err != nil {
			t.Error(err)
		}
	})
	wikiObject(t, h, "GET", base, nil, 400)
	wikiObject(t, h, "POST", base+"test", map[string]any{"url": "http://127.0.0.1:55439", "payload": map[string]any{}}, 400)
	record := wikiObject(t, h, "POST", base, map[string]any{"project_id": h.ProjectID, "name": "Events", "url": "https://1.1.1.1/", "secret": "private-secret", "events": `["created"]`}, 201)
	if _, ok := record["secret"]; ok || record["secret_configured"] != true || record["enabled"] != true {
		t.Fatal(record)
	}
	id := record["id"].(string)
	if _, err := h.Pool.Exec(ctx, `INSERT INTO webhook_delivery_logs(id,webhook_id,event_type,status_code,success,attempts) VALUES (gen_random_uuid(),$1,'created',204,true,1)`, id); err != nil {
		t.Fatal(err)
	}
	record = wikiObject(t, h, "PUT", base+id, map[string]any{"secret": nil, "enabled": false, "headers": map[string]string{"X-Test": "yes"}}, 200)
	if record["secret_configured"] != false || record["enabled"] != false {
		t.Fatal(record)
	}
	for path, want := range map[string]string{base + "?project_id=" + h.ProjectID: id, base + id + "/logs?limit=1": `"event_type":"created"`} {
		req := customFieldsRequest(h, h.Token, "GET", path, nil)
		if req.Code != 200 || !strings.Contains(req.Body.String(), want) {
			t.Fatalf("%s: %d %s", path, req.Code, req.Body.String())
		}
	}
	wikiObject(t, h, "DELETE", base+id, nil, 204)
	wikiObject(t, h, "GET", base+id+"/logs", nil, 404)
}
