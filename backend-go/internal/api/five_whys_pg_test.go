package api

import (
	"context"
	"encoding/json"
	"github.com/woyin/RDTools/backend-go/internal/security"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestFiveWhysAIProviderPG(t *testing.T) {
	h := wikiHarness(t)
	calls := 0
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls++
		var b map[string]any
		if err := json.NewDecoder(r.Body).Decode(&b); err != nil {
			t.Error(err)
		}
		if _, ok := b["response_format"]; ok {
			t.Error("text completion must not request JSON mode")
		}
		if !strings.Contains(b["messages"].([]any)[0].(map[string]any)["content"].(string), "请求超时") {
			t.Error(b)
		}
		w.Header().Set("Content-Type", "application/json")
		w.Write([]byte(`{"choices":[{"message":{"content":"为什么没有释放连接？"},"finish_reason":"stop"}]}`))
	}))
	defer upstream.Close()
	h.Server.cfg.AI = openAISettings("test-key", "test-model", upstream.URL+"/v1")
	a := wikiObject(t, h, "POST", "/api/v1/five-whys/analyses", map[string]any{"project_id": h.ProjectID, "title": "分析", "problem_statement": "请求超时"}, 201)
	path := "/api/v1/five-whys/analyses/" + a["id"].(string)
	answer := wikiObject(t, h, "POST", path+"/ai-suggest", nil, 200)
	if answer["suggestion"] != "为什么没有释放连接？" || calls != 1 {
		t.Fatal(answer, calls)
	}
	wikiObject(t, h, "POST", path+"/whys", map[string]any{"level": 5, "question": "为什么", "answer": "流程遗漏"}, 201)
	answer = wikiObject(t, h, "POST", path+"/ai-suggest", nil, 200)
	if answer["suggestion"] != nil || calls != 1 {
		t.Fatal(answer, calls)
	}
}
func TestWikiFiveWhysPermissionsPG(t *testing.T) {
	h := wikiHarness(t)
	ctx := context.Background()
	base := "/api/v1/wiki"
	space := wikiObject(t, h, "POST", base+"/spaces", map[string]any{"project_id": h.ProjectID, "name": "空间"}, 201)
	sid := space["id"].(string)
	page := wikiObject(t, h, "POST", base+"/pages", map[string]any{"space_id": sid, "title": "页"}, 201)
	pagePath := base + "/pages/" + page["id"].(string)
	comment := wikiObject(t, h, "POST", pagePath+"/comments", map[string]any{"content": "自己的评论"}, 201)
	a := wikiObject(t, h, "POST", "/api/v1/five-whys/analyses", map[string]any{"project_id": h.ProjectID, "title": "A", "problem_statement": "A"}, 201)
	b := wikiObject(t, h, "POST", "/api/v1/five-whys/analyses", map[string]any{"project_id": h.ProjectID, "title": "B", "problem_statement": "B"}, 201)
	apath := "/api/v1/five-whys/analyses/" + a["id"].(string)
	bpath := "/api/v1/five-whys/analyses/" + b["id"].(string)
	step := wikiObject(t, h, "POST", apath+"/whys", map[string]any{"level": 1, "question": "为什么", "answer": "A"}, 201)
	cross := customFieldsRequest(h, h.Token, "DELETE", bpath+"/whys/"+step["id"].(string), nil)
	if cross.Code != 404 {
		t.Fatal(cross.Code, cross.Body.String())
	}
	var outsider string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),'outsider','outsider@test',true,'member') RETURNING id::text`).Scan(&outsider); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(ctx, `DELETE FROM project_members WHERE user_id=$1::uuid`, outsider); err != nil {
			t.Error(err)
		}
		if _, err := h.Pool.Exec(ctx, `DELETE FROM users WHERE id=$1::uuid`, outsider); err != nil {
			t.Error(err)
		}
	})
	token, err := security.IssueToken(h.Server.cfg.JWTSecret, outsider, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	for _, path := range []string{pagePath, apath, "/api/v1/attachments/?entity_type=work_item&entity_id=" + h.ItemID, "/api/v1/gantt/projects/" + h.ProjectID + "/timeline"} {
		w := customFieldsRequest(h, token, "GET", path, nil)
		if w.Code != 403 {
			t.Fatal(path, w.Code, w.Body.String())
		}
		anonymous := customFieldsRequest(h, "", "GET", path, nil)
		if anonymous.Code != 401 {
			t.Fatal(path, anonymous.Code, anonymous.Body.String())
		}
	}
	if _, err = h.Pool.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'viewer')`, h.ProjectID, outsider); err != nil {
		t.Fatal(err)
	}
	read := customFieldsRequest(h, token, "GET", pagePath, nil)
	if read.Code != 200 {
		t.Fatal(read.Code, read.Body.String())
	}
	edit := customFieldsRequest(h, token, "PUT", pagePath, map[string]any{"title": "不可写"})
	if edit.Code != 403 {
		t.Fatal(edit.Code, edit.Body.String())
	}
	del := customFieldsRequest(h, token, "DELETE", base+"/comments/"+comment["id"].(string), nil)
	if del.Code != 403 {
		t.Fatal(del.Code, del.Body.String())
	}
	// Viewers can comment under the Python view permission contract.
	c := customFieldsRequest(h, token, "POST", pagePath+"/comments", map[string]any{"content": "读者评论"})
	if c.Code != 201 {
		t.Fatal(c.Code, c.Body.String())
	}
	var viewerComment map[string]any
	json.Unmarshal(c.Body.Bytes(), &viewerComment)
	own := customFieldsRequest(h, token, "DELETE", base+"/comments/"+viewerComment["id"].(string), nil)
	if own.Code != 204 {
		t.Fatal(own.Code, own.Body.String())
	}
}
