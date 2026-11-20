package store

import (
	"context"
	"errors"
	"fmt"
	"net/url"
	"os"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/migrate"
)

func extraPG(t *testing.T) (context.Context, *Store, string, string) {
	t.Helper()
	ctx := context.Background()
	base := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if base == "" {
		t.Skip("RDTOOLS_TEST_DATABASE_URL required")
	}
	conn, err := pgx.Connect(ctx, base)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if err := conn.Close(ctx); err != nil {
			t.Error(err)
		}
	})
	schema := fmt.Sprintf("workitem_extra_%d", time.Now().UnixNano())
	quoted := pgx.Identifier{schema}.Sanitize()
	if _, err = conn.Exec(ctx, "CREATE SCHEMA "+quoted); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := conn.Exec(ctx, "DROP SCHEMA "+quoted+" CASCADE"); err != nil {
			t.Error(err)
		}
	})
	if _, err = migrate.Run(ctx, conn, schema, "up", "head"); err != nil {
		t.Fatal(err)
	}
	target, err := url.Parse(base)
	if err != nil {
		t.Fatal(err)
	}
	query := target.Query()
	query.Set("search_path", schema)
	target.RawQuery = query.Encode()
	db, err := Open(ctx, target.String())
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(db.Close)
	var user, project string
	if err = db.QueryRow(ctx, `INSERT INTO users (id,username,email,is_active,role) VALUES (gen_random_uuid(),'extra','extra@example.test',true,'admin') RETURNING id::text`).Scan(&user); err != nil {
		t.Fatal(err)
	}
	if err = db.QueryRow(ctx, `INSERT INTO projects (id,name,key,status,owner_id) VALUES (gen_random_uuid(),'Extras','EX','active',$1::uuid) RETURNING id::text`, user).Scan(&project); err != nil {
		t.Fatal(err)
	}
	return ctx, db, user, project
}

func extraPGItem(t *testing.T, ctx context.Context, db *Store, project string, parent *string) string {
	t.Helper()
	var id string
	if err := db.QueryRow(ctx, `INSERT INTO work_items(id,title,type,status,priority,project_id,parent_id,clarification_questions) VALUES(gen_random_uuid(),'事项','task','todo','medium',$1::uuid,$2::uuid,'[]'::json) RETURNING id::text`, project, parent).Scan(&id); err != nil {
		t.Fatal(err)
	}
	return id
}

func TestWorkItemExtrasHierarchyAndLinksPG(t *testing.T) {
	ctx, db, user, project := extraPG(t)
	p := Principal(user, true)
	root := extraPGItem(t, ctx, db, project, nil)
	child := extraPGItem(t, ctx, db, project, &root)
	leaf := extraPGItem(t, ctx, db, project, &child)
	direct, err := db.WorkItemHierarchy(ctx, p, root, false)
	if err != nil || len(direct) != 1 || direct[0].ID != child {
		t.Fatalf("children %v: %v", direct, err)
	}
	tree, err := db.WorkItemHierarchy(ctx, p, root, true)
	if err != nil || len(tree) != 3 || tree[0].ID != root || tree[2].ID != leaf {
		t.Fatalf("tree %v: %v", tree, err)
	}
	runs, err := db.WorkItemCodingRuns(ctx, root, 50)
	if err != nil || len(runs) != 0 {
		t.Fatalf("runs %v: %v", runs, err)
	}
	link, err := db.CreateExtraWorkItemLink(ctx, p, child, root, "blocked_by")
	if err != nil || link["source_id"] != root || link["direction"] != "incoming" {
		t.Fatalf("create %v: %v", link, err)
	}
	if _, err = db.CreateExtraWorkItemLink(ctx, p, child, leaf, "blocks"); err != nil {
		t.Fatal(err)
	}
	_, err = db.CreateExtraWorkItemLink(ctx, p, leaf, root, "blocks")
	var rule RuleError
	if !errors.As(err, &rule) || rule.Status != 409 {
		t.Fatalf("cycle: %v", err)
	}
	links, err := db.ListExtraWorkItemLinks(ctx, p, root)
	if err != nil || len(links) != 1 || links[0]["blocker_done"] != false {
		t.Fatalf("links %v: %v", links, err)
	}
	if err = db.DeleteExtraWorkItemLink(ctx, p, root, link["id"].(string)); err != nil {
		t.Fatal(err)
	}
	relation, err := db.CreateExtraWorkItemLink(ctx, p, child, root, "relates_to")
	if err != nil || relation["blocker_done"] != nil {
		t.Fatalf("relation %v: %v", relation, err)
	}
	_, err = db.CreateExtraWorkItemLink(ctx, p, root, child, "relates_to")
	if !errors.As(err, &rule) || rule.Status != 409 {
		t.Fatalf("reciprocal relation: %v", err)
	}
	if err = db.DeleteExtraWorkItemLink(ctx, p, root, relation["id"].(string)); err != nil {
		t.Fatal(err)
	}
}

func TestWorkItemExtrasSpecLifecyclePG(t *testing.T) {
	ctx, db, user, project := extraPG(t)
	p := Principal(user, true)
	id := extraPGItem(t, ctx, db, project, nil)
	before, err := db.ExtraSpecSet(ctx, p, id)
	if err != nil {
		t.Fatal(err)
	}
	guard := ExtraSpecGuard{Revision: before["work_item_revision"].(int), Hash: before["rule_set_hash"].(string), Operation: "replace"}
	input := []ExtraSpecInput{{Then: " 门禁通过 ", Type: "manual_observation"}}
	replaced, err := db.MutateExtraSpecs(ctx, p, id, "", guard, input, nil)
	if err != nil {
		t.Fatal(err)
	}
	spec := replaced["specs"].([]WikiObject)[0]
	if spec["then_clause"] != "门禁通过" || spec["status"] != "unverified" {
		t.Fatalf("spec %v", spec)
	}
	replay, err := db.MutateExtraSpecs(ctx, p, id, "", guard, input, nil)
	if err != nil || replay["rule_set_hash"] != replaced["rule_set_hash"] {
		t.Fatalf("replay %v: %v", replay, err)
	}
	stale := guard
	stale.Operation = "stale"
	_, err = db.MutateExtraSpecs(ctx, p, id, "", stale, input, nil)
	var rule RuleError
	if !errors.As(err, &rule) || rule.Status != 409 {
		t.Fatalf("stale replacement: %v", err)
	}
	next := ExtraSpecGuard{Revision: replaced["work_item_revision"].(int), Hash: replaced["rule_set_hash"].(string), Operation: "verify"}
	passed := true
	verified, err := db.MutateExtraSpecs(ctx, p, id, spec["rule_id"].(string), next, nil, &passed)
	if err != nil {
		t.Fatal(err)
	}
	if verified["rule_set_hash"] != replaced["rule_set_hash"] || verified["specs"].([]WikiObject)[0]["status"] != "passed" {
		t.Fatalf("verified %v", verified)
	}
}
