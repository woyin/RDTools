package store

import (
	"context"
	"encoding/json"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/config"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestPostgresHealthAIClient(t *testing.T) {
	ctx, c := maintenanceDB(t)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/chat/completions" {
			t.Errorf("path %s", r.URL.Path)
		}
		var body struct {
			Messages []ai.Message `json:"messages"`
		}
		if e := json.NewDecoder(r.Body).Decode(&body); e != nil {
			t.Error(e)
		}
		if len(body.Messages) != 1 {
			t.Error("missing prompt")
		}
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(map[string]any{"choices": []any{map[string]any{"finish_reason": "stop", "message": map[string]any{"content": `{"risks":[{"severity":"high","title":"Native client"}]}`}}}})
	}))
	defer server.Close()
	client, e := ai.NewClient(config.AISettings{DefaultProvider: "local", Providers: map[string]config.AIProviderSettings{"local": {Model: "test-model", APIBase: server.URL}}})
	if e != nil {
		t.Fatal(e)
	}
	tx, e := c.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	defer tx.Rollback(context.Background())
	s := &Store{}
	n, e := s.RunDailyHealthTx(ctx, tx, maintenanceProject, client.ChatCompletion)
	if e != nil || n != 1 {
		t.Fatal(n, e)
	}
	maintenanceCount(t, ctx, tx, "SELECT count(*) FROM notifications WHERE title='🤖 AI 风险预警: Native client'", 1)
}
