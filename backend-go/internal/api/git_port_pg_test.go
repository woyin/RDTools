package api

import (
	"context"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestGitPortPG(t *testing.T) {
	h := wikiHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterGitPortRoutes(mux)
	h.Handler = mux
	ctx := context.Background()
	base := "/api/v1/repos/"
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(ctx, `DELETE FROM repositories WHERE project_id=$1`, h.ProjectID); err != nil {
			t.Error(err)
		}
	})
	repo := wikiObject(t, h, "POST", base, map[string]any{"project_id": h.ProjectID, "name": "Repository", "url": "https://127.0.0.1/project.git"}, 201)
	id := repo["id"].(string)
	if repo["default_branch"] != "main" {
		t.Fatal(repo)
	}
	wikiObject(t, h, "GET", base+id, nil, 200)
	wikiObject(t, h, "PUT", base+id, map[string]any{"url": "http://example.com"}, 400)
	wikiObject(t, h, "PUT", base+id, map[string]any{"default_branch": "trunk"}, 200)
	list := customFieldsRequest(h, h.Token, "GET", base+"?project_id="+h.ProjectID, nil)
	if list.Code != 200 || !strings.Contains(list.Body.String(), id) {
		t.Fatal(list.Body.String())
	}
	for _, suffix := range []string{"commits", "tree", "blob?path=README.md"} {
		result := wikiObject(t, h, "GET", base+id+"/"+suffix, nil, 500)
		if !strings.Contains(result["detail"].(string), "出站 URL 不允许指向本地或私有网络") {
			t.Fatal(result)
		}
	}
	wikiObject(t, h, "DELETE", base+id, nil, 204)
	wikiObject(t, h, "GET", base+id, nil, 404)
}

func TestGitPortReadObjects(t *testing.T) {
	ctx := context.Background()
	dir := t.TempDir()
	git := func(args ...string) {
		t.Helper()
		if _, err := runGitPort(ctx, dir, args...); err != nil {
			t.Fatal(err)
		}
	}
	git("init", "--initial-branch=main")
	if err := os.Mkdir(filepath.Join(dir, "folder"), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "folder", "f.txt"), []byte("hello"), 0600); err != nil {
		t.Fatal(err)
	}
	git("add", ".")
	git("-c", "user.name=RDTools", "-c", "user.email=test@example.test", "commit", "-m", "initial | subject")
	commits, err := readGitPortObject(ctx, dir, "commits", "main", "folder/f.txt", 20)
	if err != nil || len(commits.([]map[string]string)) != 1 || commits.([]map[string]string)[0]["message"] != "initial | subject" {
		t.Fatalf("commits: %v %v", commits, err)
	}
	tree, err := readGitPortObject(ctx, dir, "tree", "main", "folder", 20)
	if err != nil || len(tree.([]map[string]any)) != 1 || tree.([]map[string]any)[0]["path"] != "folder/f.txt" {
		t.Fatalf("tree: %v %v", tree, err)
	}
	blob, err := readGitPortObject(ctx, dir, "blob", "main", "folder/f.txt", 20)
	if err != nil || blob.(map[string]string)["content"] != "hello" {
		t.Fatalf("blob: %v %v", blob, err)
	}
}
