package api

import (
	"context"
	"strings"
	"testing"
)

func TestSearchWikiAndCommentsPG(t *testing.T) {
	h := wikiHarness(t)
	space := wikiObject(t, h, "POST", "/api/v1/wiki/spaces", map[string]any{"project_id": h.ProjectID, "name": "search space"}, 201)
	page := wikiObject(t, h, "POST", "/api/v1/wiki/pages", map[string]any{"space_id": space["id"], "title": "needle wiki", "content": "needle body"}, 201)
	ctx := context.Background()
	var commentID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO comments(id,entity_type,entity_id,author_id,content) VALUES(gen_random_uuid(),'work_item',$1::uuid,$2::uuid,'needle comment') RETURNING id::text`, h.ItemID, h.UserID).Scan(&commentID); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM comments WHERE id=$1::uuid`, commentID); err != nil {
			t.Error(err)
		}
	})
	hits, total, err := h.Server.store.GlobalSearch(ctx, "needle", []string{"wiki_page", "comment"}, h.ProjectID, 20)
	if err != nil {
		t.Fatal(err)
	}
	if total != 2 || len(hits) != 2 {
		t.Fatalf("hits=%#v total=%d", hits, total)
	}
	if hits[0].EntityID != page["id"] || hits[0].SourceVersion == nil || *hits[0].SourceVersion != "wiki_version:1" || hits[0].ProjectID != nil {
		t.Fatalf("wiki hit: %#v", hits[0])
	}
	if hits[1].EntityID != commentID || hits[1].SourceVersion == nil || !strings.HasPrefix(*hits[1].SourceVersion, "sha256:") || hits[1].Score != 1 {
		t.Fatalf("comment hit: %#v", hits[1])
	}
	var otherProject string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO projects(id,name,key,status,owner_id) VALUES(gen_random_uuid(),'other',$1,'active',$2::uuid) RETURNING id::text`, "S"+harnessSuffix(t), h.UserID).Scan(&otherProject); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { h.Pool.Exec(context.Background(), `DELETE FROM projects WHERE id=$1::uuid`, otherProject) })
	hits, total, err = h.Server.store.GlobalSearch(ctx, "needle", []string{"wiki_page", "comment"}, otherProject, 20)
	if err != nil || total != 0 || len(hits) != 0 {
		t.Fatalf("cross project leak: %v %#v %d", err, hits, total)
	}
}
