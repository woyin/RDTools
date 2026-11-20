package api

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http/httptest"
	"testing"
)

func TestTeamCRUDPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	handler := h.Server.Handler()
	ctx := context.Background()
	key := "TEAM" + harnessSuffix(t)
	t.Cleanup(func() {
		for _, sql := range []string{`DELETE FROM team_members WHERE team_id IN(SELECT id FROM teams WHERE key=$1)`, `DELETE FROM teams WHERE key=$1`} {
			if _, err := h.Pool.Exec(context.Background(), sql, key); err != nil {
				t.Error(err)
			}
		}
	})
	do := func(method, target string, body any) *httptest.ResponseRecorder {
		data, err := json.Marshal(body)
		if err != nil {
			t.Fatal(err)
		}
		r := httptest.NewRequest(method, target, bytes.NewReader(data))
		r.Header.Set("Authorization", "Bearer "+h.Token)
		r.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}
	body := map[string]any{"name": "团队", "key": key}
	if denied := do("POST", "/api/v1/teams/", body); denied.Code != 403 {
		t.Fatalf("member create: %d %s", denied.Code, denied.Body.String())
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET role='manager' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	created := do("POST", "/api/v1/teams/", body)
	if created.Code != 201 {
		t.Fatalf("create: %d %s", created.Code, created.Body.String())
	}
	var team teamResponse
	if err := json.Unmarshal(created.Body.Bytes(), &team); err != nil {
		t.Fatal(err)
	}
	if team.Status != "active" || team.PortfolioID != nil {
		t.Fatalf("defaults: %+v", team)
	}
	if duplicate := do("POST", "/api/v1/teams/", body); duplicate.Code != 409 {
		t.Fatalf("duplicate: %d %s", duplicate.Code, duplicate.Body.String())
	}
	if detail := do("GET", "/api/v1/teams/"+team.ID, nil); detail.Code != 200 {
		t.Fatalf("detail: %d %s", detail.Code, detail.Body.String())
	}
	updated := do("PUT", "/api/v1/teams/"+team.ID, map[string]any{"status": "archived"})
	if updated.Code != 200 {
		t.Fatalf("update: %d %s", updated.Code, updated.Body.String())
	}
	members := "/api/v1/teams/" + team.ID + "/members"
	added := do("POST", members, map[string]any{"user_id": h.UserID})
	if added.Code != 201 {
		t.Fatalf("member add: %d %s", added.Code, added.Body.String())
	}
	var member teamMemberResponse
	if err := json.Unmarshal(added.Body.Bytes(), &member); err != nil {
		t.Fatal(err)
	}
	if member.Role != "member" || member.Username == nil {
		t.Fatalf("member default/name: %+v", member)
	}
	if duplicate := do("POST", members, map[string]any{"user_id": h.UserID}); duplicate.Code != 409 {
		t.Fatalf("duplicate member: %d", duplicate.Code)
	}
	if updated := do("PUT", members+"/"+h.UserID, map[string]any{"role": "owner"}); updated.Code != 200 {
		t.Fatalf("member update: %d %s", updated.Code, updated.Body.String())
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET role='member' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	if list := do("GET", members, nil); list.Code != 200 {
		t.Fatalf("member read: %d", list.Code)
	}
	if denied := do("DELETE", members+"/"+h.UserID, nil); denied.Code != 403 {
		t.Fatalf("member cannot administer: %d", denied.Code)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET role='manager' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	deleted := do("DELETE", members+"/"+h.UserID, nil)
	if deleted.Code != 204 || deleted.Body.Len() != 0 {
		t.Fatalf("delete: %d %s", deleted.Code, deleted.Body.String())
	}
	if missing := do("DELETE", members+"/"+h.UserID, nil); missing.Code != 404 {
		t.Fatalf("missing member: %d", missing.Code)
	}
}
