package api

import (
	"context"
	"encoding/json"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestIMIntegrationPG(t *testing.T) {
	h := wikiHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterIMIntegrationRoutes(mux)
	h.Handler = mux
	ctx := context.Background()
	var id string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO integrations (id,project_id,integration_type,name,config,enabled,webhook_token)
 VALUES (gen_random_uuid(),$1,'slack','Slack','{"webhook_url":"http://127.0.0.1:55439"}',true,gen_random_uuid()::text) RETURNING id`, h.ProjectID).Scan(&id); err != nil {
		t.Fatal(err)
	}
	path := "/api/v1/im-integration/" + id + "/send"
	notification := map[string]any{"title": "RDTools", "message": "测试"}
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(ctx, `DELETE FROM integrations WHERE id=$1`, id); err != nil {
			t.Error(err)
		}
	})
	var owner string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users (id,username,email,is_active,role)
 VALUES (gen_random_uuid(),'im-test-owner','im-test-owner@example.test',true,'member') RETURNING id`).Scan(&owner); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE projects SET owner_id=$2 WHERE id=$1`, h.ProjectID, owner); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE project_members SET role='viewer' WHERE project_id=$1 AND user_id=$2`, h.ProjectID, h.UserID); err != nil {
		t.Fatal(err)
	}
	wikiObject(t, h, "POST", path, notification, 403)
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET role='admin' WHERE id=$1`, h.UserID); err != nil {
		t.Fatal(err)
	}
	result := wikiObject(t, h, "POST", path, notification, 200)
	if result["status"] != "error" {
		t.Fatal(result)
	}
	wikiObject(t, h, "POST", path, map[string]any{}, 422)
	wikiObject(t, h, "POST", "/api/v1/im-integration/00000000-0000-0000-0000-000000000001/send", notification, 404)
}

func TestIMIntegrationPayload(t *testing.T) {
	title, message := "title", "body"
	n := imNotification{Title: &title, Message: &message, URL: "https://example.com/item", Mentions: []string{"U123"}}
	for platform, want := range map[string]string{"feishu": "<at user_id=U123>U123</at>", "dingtalk": "[查看详情](https://example.com/item)", "slack": "<@U123>"} {
		target, payload := imMessagePayload(store.IMIntegrationDestination{Platform: platform, WebhookURL: "https://example.com/?token=1", Secret: "test"}, n, time.UnixMilli(1))
		data, err := json.Marshal(payload)
		if err != nil || !strings.Contains(strings.NewReplacer(`\u003c`, "<", `\u003e`, ">").Replace(string(data)), want) {
			t.Fatalf("%s: %s %v", platform, data, err)
		}
		if strings.Contains(target, "&timestamp=1&sign=") != (platform == "dingtalk") {
			t.Fatal(target)
		}
	}
	command := store.ParseIMCommand(store.ExtractIMMessageText("feishu", map[string]any{"event": map[string]any{"message": map[string]any{"message_type": "text", "content": `{"text":"/Status rd-31"}`}}}))
	if command == nil || command.Command != "status" || command.WorkItemNumber == nil || *command.WorkItemNumber != "RD-31" {
		t.Fatal(command)
	}
}
