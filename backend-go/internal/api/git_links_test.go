package api

import (
	"context"
	"encoding/json"
	"net/http/httptest"
	"testing"
)

func TestWorkItemGitLinksPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	ctx := context.Background()
	handler := h.Server.Handler()
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(context.Background(), `UPDATE work_items SET project_id=$1::uuid WHERE id=$2::uuid`, h.ProjectID, h.ItemID); err != nil {
			t.Error(err)
		}
		for _, sql := range []string{`DELETE FROM git_work_item_links WHERE project_id=$1::uuid`, `DELETE FROM integrations WHERE project_id=$1::uuid`} {
			if _, err := h.Pool.Exec(context.Background(), sql, h.ProjectID); err != nil {
				t.Error(err)
			}
		}
	})
	var integration string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO integrations(id,project_id,integration_type,name,config,enabled,webhook_token) VALUES(gen_random_uuid(),$1::uuid,'github','代码库','{"api_key":"private"}',true,$2) RETURNING id::text`, h.ProjectID, harnessSuffix(t)).Scan(&integration); err != nil {
		t.Fatal(err)
	}
	for _, kind := range []string{"commit", "branch"} {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO git_work_item_links(id,integration_id,project_id,work_item_id,link_type,external_id,title,metadata,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3::uuid,$4,$4,'关联','{}','2026-01-01','2026-01-01')`, integration, h.ProjectID, h.ItemID, kind); err != nil {
			t.Fatal(err)
		}
	}
	do := func(token string) *httptest.ResponseRecorder {
		r := httptest.NewRequest("GET", "/api/v1/git-integration/work-items/"+h.ItemID+"/links", nil)
		r.Header.Set("Authorization", "Bearer "+token)
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}
	response := do(h.Token)
	if response.Code != 200 {
		t.Fatalf("links: %d %s", response.Code, response.Body.String())
	}
	var body struct {
		Links []gitWorkItemLinkResponse `json:"links"`
	}
	if err := json.Unmarshal(response.Body.Bytes(), &body); err != nil {
		t.Fatal(err)
	}
	if len(body.Links) != 2 || body.Links[0].LinkType != "branch" || body.Links[1].Provider != "github" {
		t.Fatalf("ordering/provider: %s", response.Body.String())
	}
	other := newAIHarness(t, openAISettings("", "", ""))
	if denied := do(other.Token); denied.Code != 403 {
		t.Fatalf("outsider: %d %s", denied.Code, denied.Body.String())
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET project_id=NULL WHERE id=$1::uuid`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	response = do(h.Token)
	if response.Code != 200 {
		t.Fatalf("projectless: %d %s", response.Code, response.Body.String())
	}
	if err := json.Unmarshal(response.Body.Bytes(), &body); err != nil {
		t.Fatal(err)
	}
	if len(body.Links) != 0 {
		t.Fatalf("projectless must not return project links: %s", response.Body.String())
	}
}
