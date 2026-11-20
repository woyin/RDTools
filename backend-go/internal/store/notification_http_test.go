package store

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestNotificationHTTPPG(t *testing.T) {
	s := aiTestDatabase(t)
	project, _, user, _ := aiFixture(t, s)
	ctx := context.Background()
	t.Cleanup(func() {
		for _, query := range []string{`DELETE FROM notifications WHERE project_id=$1::uuid`, `DELETE FROM notification_channels WHERE project_id=$1::uuid`} {
			if _, err := s.pool.Exec(context.Background(), query, project); err != nil {
				t.Error(err)
			}
		}
	})
	var payload map[string]any
	calls := 0
	status := http.StatusCreated
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls++
		if r.Method != "POST" {
			t.Error(r.Method)
		}
		if err := json.NewDecoder(r.Body).Decode(&payload); err != nil {
			t.Error(err)
		}
		w.WriteHeader(status)
	}))
	defer upstream.Close()
	factory := func(context.Context, string) (*http.Client, error) { return upstream.Client(), nil }
	for _, kind := range []string{"webhook", "slack"} {
		var channel string
		if err := s.pool.QueryRow(ctx, `INSERT INTO notification_channels(id,project_id,name,channel_type,target,is_active) VALUES(gen_random_uuid(),$1::uuid,$2::text||' HTTP',$2::text,$3,true) RETURNING id::text`, project, kind, upstream.URL).Scan(&channel); err != nil {
			t.Fatal(err)
		}
		in := CreateNotificationParams{ProjectID: project, ChannelID: &channel, RecipientID: &user, Title: "测试通知", Message: "实际投递"}
		sent, err := s.createNotification(ctx, in, factory)
		if err != nil || sent.Status != "sent" || sent.SentAt == nil {
			t.Fatalf("send: %#v %v", sent, err)
		}
		base := payload
		if kind == "slack" {
			if payload["text"] != "*测试通知*\n实际投递" {
				t.Fatalf("Slack text: %#v", payload)
			}
			base = payload["metadata"].(map[string]any)["event_payload"].(map[string]any)
		}
		if base["notification_id"] != sent.ID || base["recipient_id"] != user || base["project_id"] != project {
			t.Fatalf("payload: %#v", payload)
		}
		status = http.StatusFound
		failed, err := s.createNotification(ctx, in, factory)
		if err != nil || failed.Status != "failed" || failed.SentAt != nil {
			t.Fatalf("redirect accepted: %#v %v", failed, err)
		}
		before := calls
		blocked, err := s.CreateNotification(ctx, in)
		if err != nil || blocked.Status != "failed" || calls != before {
			t.Fatalf("private URL not blocked: %#v %v calls=%d want=%d", blocked, err, calls, before)
		}
		status = http.StatusCreated
	}
}
