package api

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestE11SignedGitHubWebhookToLinksPG(t *testing.T) {
	h := testingIsolatedHarness(t)
	ctx := context.Background()
	t.Cleanup(func() {
		for _, statement := range []string{
			`DELETE FROM delivery_webhook_events WHERE integration_id IN (SELECT id FROM integrations WHERE project_id=$1::uuid)`,
			`DELETE FROM integration_events WHERE integration_id IN (SELECT id FROM integrations WHERE project_id=$1::uuid)`,
			`DELETE FROM git_work_item_links WHERE project_id=$1::uuid`,
			`DELETE FROM integrations WHERE project_id=$1::uuid`,
			`DELETE FROM repositories WHERE project_id=$1::uuid`,
		} {
			if _, err := h.Pool.Exec(context.Background(), statement, h.ProjectID); err != nil {
				t.Errorf("cleanup %q: %v", statement, err)
			}
		}
	})
	suffix := harnessSuffix(t)
	var integrationID, token string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO integrations(id,project_id,integration_type,name,config,enabled,webhook_token)
		VALUES(gen_random_uuid(),$1::uuid,'github','E11 webhook',$2,true,$3) RETURNING id::text,webhook_token`,
		h.ProjectID, `{"webhook_secret":"secret","repo_url":"https://github.com/acme/e11.git"}`, "e11-"+suffix).Scan(&integrationID, &token); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO repositories(id,project_id,name,url,default_branch)
		VALUES(gen_random_uuid(),$1::uuid,'e11','https://github.com/acme/e11.git','main')`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET number=7 WHERE id=$1::uuid`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	var projectKey string
	if err := h.Pool.QueryRow(ctx, `SELECT key FROM projects WHERE id=$1::uuid`, h.ProjectID).Scan(&projectKey); err != nil {
		t.Fatal(err)
	}
	key := projectKey + "-7"
	headSHA := "abcdef1234567890abcdef1234567890abcdef12"
	body := map[string]any{
		"action":     "opened",
		"repository": map[string]any{"full_name": "acme/e11"},
		"pull_request": map[string]any{
			"number":   float64(11),
			"title":    key + " signed webhook",
			"body":     "closes " + key,
			"html_url": "https://github.com/acme/e11/pull/11",
			"head":     map[string]any{"ref": "feature/" + key, "sha": headSHA},
			"user":     map[string]any{"login": "alice"},
		},
	}
	raw, err := json.Marshal(body)
	if err != nil {
		t.Fatal(err)
	}
	mux := http.NewServeMux()
	mux.HandleFunc("POST /api/v1/integrations/webhooks/{integration_id}/{token}", h.Server.integrationWebhook)
	mux.HandleFunc("GET /api/v1/git-integration/work-items/{work_item_id}/links", h.Server.listWorkItemGitLinks)
	post := func(delivery string, signed bool) *httptest.ResponseRecorder {
		request := httptest.NewRequest("POST", "/api/v1/integrations/webhooks/"+integrationID+"/"+token, bytes.NewReader(raw))
		request.Header.Set("X-GitHub-Delivery", delivery)
		request.Header.Set("X-GitHub-Event", "pull_request")
		if signed {
			request.Header.Set("X-Hub-Signature-256", "sha256="+store.OutboundWebhookSignature("secret", raw))
		} else {
			request.Header.Set("X-Hub-Signature-256", "sha256=bad")
		}
		recorder := httptest.NewRecorder()
		mux.ServeHTTP(recorder, request)
		return recorder
	}
	if rejected := post("e11-bad-signature", false); rejected.Code != http.StatusForbidden {
		t.Fatalf("bad signature: %d %s", rejected.Code, rejected.Body.String())
	}
	accepted := post("e11-api-pr-1", true)
	if accepted.Code != http.StatusOK || !strings.Contains(accepted.Body.String(), `"duplicated":false`) {
		t.Fatalf("signed webhook: %d %s", accepted.Code, accepted.Body.String())
	}
	var provider, event, payloadRaw, configRaw string
	if err := h.Pool.QueryRow(ctx, `SELECT e.provider,e.event_type,e.payload,i.config FROM delivery_webhook_events e
		JOIN integrations i ON i.id=e.integration_id WHERE e.integration_id=$1::uuid AND e.delivery_id='e11-api-pr-1'`,
		integrationID).Scan(&provider, &event, &payloadRaw, &configRaw); err != nil {
		t.Fatal(err)
	}
	var payload map[string]any
	decoder := json.NewDecoder(strings.NewReader(payloadRaw))
	decoder.UseNumber()
	if err := decoder.Decode(&payload); err != nil {
		t.Fatal(err)
	}
	if provider != "github" || event != "pull_request" || payload["action"] != "opened" || configRaw == "" {
		t.Fatalf("stored delivery: provider=%q event=%q payload=%v config=%q", provider, event, payload, configRaw)
	}
	ran, err := h.Server.ProcessOneIntegrationDelivery(ctx, "e11-api-worker")
	if err != nil || !ran {
		t.Fatalf("worker: ran=%v err=%v", ran, err)
	}
	request := httptest.NewRequest("GET", "/api/v1/git-integration/work-items/"+h.ItemID+"/links", nil)
	request.Header.Set("Authorization", "Bearer "+h.Token)
	recorder := httptest.NewRecorder()
	mux.ServeHTTP(recorder, request)
	if recorder.Code != http.StatusOK {
		t.Fatalf("links: %d %s", recorder.Code, recorder.Body.String())
	}
	var out struct {
		Links []struct {
			LinkType   string `json:"link_type"`
			ExternalID string `json:"external_id"`
		} `json:"links"`
	}
	if err := json.Unmarshal(recorder.Body.Bytes(), &out); err != nil {
		t.Fatal(err)
	}
	seen := map[string]bool{}
	for _, link := range out.Links {
		seen[link.LinkType+"/"+link.ExternalID] = true
	}
	for _, want := range []string{"branch/feature/" + key, "commit/" + headSHA, "pull_request/11"} {
		if !seen[want] {
			t.Fatalf("missing %s in %s", want, recorder.Body.String())
		}
	}
}
