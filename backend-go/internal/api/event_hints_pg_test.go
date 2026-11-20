package api

import (
	"bufio"
	"context"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"
)

func TestProjectEventHintsPG(t *testing.T) {
	redisURL := os.Getenv("RDTOOLS_TEST_REDIS_URL")
	if redisURL == "" {
		t.Skip("RDTOOLS_TEST_REDIS_URL required")
	}
	for _, mode := range []string{"connected", "unavailable"} {
		t.Run(mode, func(t *testing.T) {
			h := wikiHarness(t)
			url := redisURL
			if mode == "unavailable" {
				url = "redis://127.0.0.1:1/0"
			}
			if err := h.Server.store.ConfigureEventHints(url); err != nil {
				t.Fatal(err)
			}
			ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
			defer cancel()
			t.Cleanup(func() {
				if _, err := h.Pool.Exec(context.Background(), `DELETE FROM activity_logs WHERE project_id=$1::uuid`, h.ProjectID); err != nil {
					t.Error(err)
				}
			})
			server := httptest.NewServer(h.Server.Handler())
			defer server.Close()
			request, err := http.NewRequestWithContext(ctx, "GET", server.URL+"/api/v1/events/projects/"+h.ProjectID+"/stream?after=0", nil)
			if err != nil {
				t.Fatal(err)
			}
			request.Header.Set("Authorization", "Bearer "+h.Token)
			response, err := http.DefaultClient.Do(request)
			if err != nil {
				t.Fatal(err)
			}
			defer response.Body.Close()
			if response.StatusCode != 200 {
				t.Fatalf("status=%d", response.StatusCode)
			}
			if _, err := h.Pool.Exec(ctx, `INSERT INTO activity_logs(id,project_id,project_sequence,user_id,action,entity_type,entity_id,entity_title) VALUES(gen_random_uuid(),$1::uuid,1,$2::uuid,'hint.persisted','work_item',$3::uuid,'event')`, h.ProjectID, h.UserID, h.ItemID); err != nil {
				t.Fatal(err)
			}
			notified := h.Server.store.NotifyProjectEvent(ctx, h.ProjectID)
			if mode == "connected" && !notified || mode == "unavailable" && notified {
				t.Fatalf("notify=%v mode=%s", notified, mode)
			}
			reader := bufio.NewReader(response.Body)
			for {
				line, err := reader.ReadString('\n')
				if err != nil {
					t.Fatal(err)
				}
				if strings.HasPrefix(line, "data: ") {
					if !strings.Contains(line, "hint.persisted") {
						t.Fatalf("event not read from database: %s", line)
					}
					break
				}
			}
		})
	}
}
