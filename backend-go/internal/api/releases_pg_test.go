package api

import (
	"encoding/json"
	"net/http"
	"testing"
)

func TestReleasesAndTestCasesCRUDPG(t *testing.T) {
	h := testingIsolatedHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterReleaseRoutes(mux)
	h.Server.RegisterTestCaseRoutes(mux)
	h.Handler = mux
	request := func(method, path string, body any, status int) map[string]any {
		w := customFieldsRequest(h, h.Token, method, path, body)
		customFieldsStatus(t, w, status)
		out := map[string]any{}
		if status != 204 {
			if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
				t.Fatal(err)
			}
		}
		return out
	}
	release := request("POST", "/api/v1/releases/", map[string]any{"project_id": h.ProjectID, "name": "上线", "version": "1.0", "release_notes": "原有说明"}, 201)
	id := release["id"].(string)
	request("GET", "/api/v1/releases/"+id, nil, 200)
	item := request("POST", "/api/v1/releases/"+id+"/items", map[string]any{"title": "", "work_item_id": h.ItemID}, 201)
	if item["title"] != h.ItemTitle {
		t.Fatal(item)
	}
	request("PUT", "/api/v1/releases/"+id+"/items/"+item["id"].(string), map[string]any{"notes": "已验证", "status": "verified"}, 200)
	request("PUT", "/api/v1/releases/"+id, map[string]any{"description": nil, "version": "1.1"}, 200)
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "POST", "/api/v1/releases/"+id+"/notes/draft", map[string]any{}), 503)
	release = request("GET", "/api/v1/releases/"+id, nil, 200)
	if release["release_notes"] != "原有说明" {
		t.Fatal(release)
	}
	request("DELETE", "/api/v1/releases/"+id+"/items/"+item["id"].(string), nil, 204)
	request("DELETE", "/api/v1/releases/"+id, nil, 204)
	c := request("POST", "/api/v1/test-cases/", map[string]any{"project_id": h.ProjectID, "title": "登录", "steps": "1. 输入账号", "work_item_id": h.ItemID}, 201)
	caseID := c["id"].(string)
	if c["steps"] != "1. 输入账号" || c["status"] != "draft" {
		t.Fatal(c)
	}
	request("PUT", "/api/v1/test-cases/"+caseID, map[string]any{"steps": nil, "status": "passed"}, 200)
	for _, path := range []string{"/api/v1/test-cases/?project_id=" + h.ProjectID, "/api/v1/test-cases/by-work-item/" + h.ItemID, "/api/v1/test-cases/by-requirement/" + h.ItemID} {
		w := customFieldsRequest(h, h.Token, "GET", path, nil)
		customFieldsStatus(t, w, 200)
		var list []map[string]any
		if err := json.Unmarshal(w.Body.Bytes(), &list); err != nil || len(list) != 1 {
			t.Fatal(w.Body.String(), err)
		}
	}
	request("DELETE", "/api/v1/test-cases/"+caseID, nil, 204)
}
