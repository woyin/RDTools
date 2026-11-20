package api

import (
	"bufio"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strconv"
	"strings"
	"testing"
	"time"
)

func TestProjectEventsPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	ctx := context.Background()
	handler := h.Server.Handler()
	t.Cleanup(func() {
		_, err := h.Pool.Exec(context.Background(), `DELETE FROM activity_logs WHERE project_id=$1::uuid`, h.ProjectID)
		if err != nil {
			t.Error(err)
		}
	})
	var legacyID string
	for seq := 1; seq <= 3; seq++ {
		var id string
		if err := h.Pool.QueryRow(ctx, `INSERT INTO activity_logs(id,project_id,project_sequence,user_id,action,entity_type,entity_id,entity_title,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2,$3::uuid,$4,'work_item',$5::uuid,'事项',$6::timestamp,$6::timestamp) RETURNING id::text`, h.ProjectID, seq, h.UserID, "action."+strconv.Itoa(seq), h.ItemID, "2026-01-0"+strconv.Itoa(seq)).Scan(&id); err != nil {
			t.Fatal(err)
		}
		if seq == 1 {
			legacyID = id
		}
	}
	do := func(target, token string) *httptest.ResponseRecorder {
		r := httptest.NewRequest("GET", target, nil)
		r.Header.Set("Authorization", "Bearer "+token)
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}
	recent := do("/api/v1/events/projects/"+h.ProjectID+"/recent?limit=2", h.Token)
	if recent.Code != 200 {
		t.Fatalf("recent %d %s", recent.Code, recent.Body.String())
	}
	var rows []map[string]any
	if err := json.Unmarshal(recent.Body.Bytes(), &rows); err != nil {
		t.Fatal(err)
	}
	if len(rows) != 2 || rows[0]["action"] != "action.2" || rows[1]["action"] != "action.3" {
		t.Fatalf("recent order: %s", recent.Body.String())
	}
	legacy := "2026-01-01T00:00:00|" + legacyID
	events, err := h.Server.store.ProjectEvents(ctx, h.ProjectID, &legacy, 200, false)
	if err != nil || len(events) != 2 {
		t.Fatalf("legacy: %v %+v", err, events)
	}
	tx, err := h.Pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback(ctx)
	if _, err := tx.Exec(ctx, `INSERT INTO activity_logs(id,project_id,project_sequence,user_id,action,entity_type,entity_id,entity_title) VALUES(gen_random_uuid(),$1::uuid,4,$2::uuid,'uncommitted','work_item',$3::uuid,'事项')`, h.ProjectID, h.UserID, h.ItemID); err != nil {
		t.Fatal(err)
	}
	cursor := "3"
	events, err = h.Server.store.ProjectEvents(ctx, h.ProjectID, &cursor, 200, false)
	if err != nil || len(events) != 0 {
		t.Fatalf("uncommitted event leaked: %v %+v", err, events)
	}
	if err := tx.Commit(ctx); err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(handler)
	defer server.Close()
	streamCtx, cancel := context.WithTimeout(ctx, 4*time.Second)
	defer cancel()
	request, err := http.NewRequestWithContext(streamCtx, "GET", server.URL+"/api/v1/events/projects/"+h.ProjectID+"/stream?after=2", nil)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Authorization", "Bearer "+h.Token)
	request.Header.Set("Last-Event-ID", "1")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != 200 || !strings.HasPrefix(response.Header.Get("Content-Type"), "text/event-stream") {
		t.Fatalf("SSE headers: %d %v", response.StatusCode, response.Header)
	}
	reader := bufio.NewReader(response.Body)
	ids := []string{}
	for len(ids) < 2 {
		line, err := reader.ReadString('\n')
		if err != nil {
			t.Fatal(err)
		}
		if strings.HasPrefix(line, "id: ") {
			ids = append(ids, strings.TrimSpace(strings.TrimPrefix(line, "id: ")))
		}
	}
	if ids[0] != "3" || ids[1] != "4" {
		t.Fatalf("query cursor must override header: %v", ids)
	}
	other := newAIHarness(t, openAISettings("", "", ""))
	denied := do("/api/v1/events/projects/"+h.ProjectID+"/stream", other.Token)
	if denied.Code != 403 || strings.Contains(denied.Header().Get("Content-Type"), "event-stream") {
		t.Fatalf("visibility must precede stream bytes: %d %s", denied.Code, denied.Body.String())
	}
}

func TestRunEventReplayPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	ctx := context.Background()
	var run string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO agent_runs(id,user_id,project_id,goal,status,step_count,attempt) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'event test','running',0,1) RETURNING id::text`, h.UserID, h.ProjectID).Scan(&run); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		for _, sql := range []string{`DELETE FROM run_events WHERE run_id=$1::uuid`, `DELETE FROM agent_runs WHERE id=$1::uuid`} {
			if _, err := h.Pool.Exec(context.Background(), sql, run); err != nil {
				t.Error(err)
			}
		}
	})
	for seq := 1; seq <= 2; seq++ {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO run_events(id,run_id,seq,attempt,type,payload) VALUES(gen_random_uuid(),$1::uuid,$2,1,'step','{"value":9007199254740993,"type":"payload_override"}'::json)`, run, seq); err != nil {
			t.Fatal(err)
		}
	}
	handler := h.Server.Handler()
	do := func(token string) *httptest.ResponseRecorder {
		r := httptest.NewRequest("GET", "/api/v1/events/runs/"+run+"/replay?after_seq=0&limit=1", nil)
		r.Header.Set("Authorization", "Bearer "+token)
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}
	response := do(h.Token)
	if response.Code != 200 || !strings.Contains(response.Body.String(), "9007199254740993") {
		t.Fatalf("replay: %d %s", response.Code, response.Body.String())
	}
	var body struct {
		Last   int              `json:"last_seq"`
		More   bool             `json:"has_more"`
		Events []map[string]any `json:"events"`
	}
	if err := json.Unmarshal(response.Body.Bytes(), &body); err != nil {
		t.Fatal(err)
	}
	if body.Last != 1 || !body.More || len(body.Events) != 1 || body.Events[0]["type"] != "step" {
		t.Fatalf("envelope: %s", response.Body.String())
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE agent_runs SET project_id=NULL WHERE id=$1::uuid`, run); err != nil {
		t.Fatal(err)
	}
	other := newAIHarness(t, openAISettings("", "", ""))
	if denied := do(other.Token); denied.Code != 403 {
		t.Fatalf("private run: %d %s", denied.Code, denied.Body.String())
	}
}
