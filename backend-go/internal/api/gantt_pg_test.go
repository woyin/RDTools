package api

import (
	"context"
	"errors"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"testing"
)

func TestGanttMappingsPG(t *testing.T) {
	h := wikiHarness(t)
	ctx := context.Background()
	var second, pred, succ, legacy, link string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items(id,title,type,status,priority,clarification_questions,project_id,reporter_id) VALUES(gen_random_uuid(),'mapped successor','task','needs_triage','medium','[]'::json,$1::uuid,$2::uuid) RETURNING id::text`, h.ProjectID, h.UserID).Scan(&second); err != nil {
		t.Fatal(err)
	}
	for _, target := range []*string{&pred, &succ} {
		if err := h.Pool.QueryRow(ctx, `INSERT INTO gantt_tasks(id,project_id,title,task_type,status,progress,sort_order) VALUES(gen_random_uuid(),$1::uuid,'legacy','task','not_started',0,0) RETURNING id::text`, h.ProjectID).Scan(target); err != nil {
			t.Fatal(err)
		}
	}
	for _, pair := range [][2]string{{pred, h.ItemID}, {succ, second}} {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO gantt_task_mappings(id,project_id,legacy_task_id,target_entity_type,target_entity_id,mapping_status) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'work_item',$3::uuid,'mapped_with_notes')`, h.ProjectID, pair[0], pair[1]); err != nil {
			t.Fatal(err)
		}
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO gantt_dependencies(id,predecessor_id,successor_id,dep_type,lag_days) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'finish_to_start',0) RETURNING id::text`, pred, succ).Scan(&legacy); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO work_item_links(id,source_id,target_id,link_type,created_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'blocks',now()) RETURNING id::text`, h.ItemID, second).Scan(&link); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO gantt_dependency_mappings(id,project_id,legacy_dependency_id,work_item_link_id,mapping_status) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3::uuid,'projected')`, h.ProjectID, legacy, link); err != nil {
		t.Fatal(err)
	}
	timeline := wikiObject(t, h, "GET", "/api/v1/gantt/projects/"+h.ProjectID+"/timeline", nil, 200)
	deps := timeline["dependencies"].([]any)
	if len(deps) != 1 || deps[0].(map[string]any)["origin"] != "work_item_link" {
		t.Fatal(timeline)
	}
	report := wikiObject(t, h, "GET", "/api/v1/gantt/projects/"+h.ProjectID+"/migration-report", nil, 200)
	if report["tasks"].(map[string]any)["mapped_with_notes"] != float64(2) || report["dependencies"].(map[string]any)["projected"] != float64(1) {
		t.Fatal(report)
	}
	reused := wikiObject(t, h, "POST", "/api/v1/gantt/dependencies", map[string]any{"predecessor_id": pred, "successor_id": succ}, 201)
	if reused["id"] != link {
		t.Fatal(reused)
	}
	wikiObject(t, h, "DELETE", "/api/v1/gantt/dependencies/"+legacy, nil, 204)
	var pointer *string
	if err := h.Pool.QueryRow(ctx, `SELECT work_item_link_id::text FROM gantt_dependency_mappings WHERE legacy_dependency_id=$1::uuid`, legacy).Scan(&pointer); err != nil || pointer != nil {
		t.Fatal(pointer, err)
	}
	unlinked := customFieldsRequest(h, h.Token, "DELETE", "/api/v1/gantt/dependencies/"+legacy, nil)
	if unlinked.Code != 409 {
		t.Fatal(unlinked.Code, unlinked.Body.String())
	}
}

func TestGanttCanonicalBlockTxPG(t *testing.T) {
	h := wikiHarness(t)
	ctx := context.Background()
	tx, err := h.Pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback(ctx)
	p := authz.Principal{UserID: h.UserID}
	var second string
	if err = tx.QueryRow(ctx, `INSERT INTO work_items(id,title,type,status,priority,clarification_questions,project_id,reporter_id) VALUES(gen_random_uuid(),'uncommitted target','task','needs_triage','medium','[]'::json,$1::uuid,$2::uuid) RETURNING id::text`, h.ProjectID, h.UserID).Scan(&second); err != nil {
		t.Fatal(err)
	}
	link, created, err := h.Server.store.CanonicalWorkItemBlockTx(ctx, tx, p, second, h.ItemID, "blocked_by", false, "work_item")
	if err != nil || !created || link["source_id"] != h.ItemID || link["target_id"] != second || link["link_type"] != "blocks" {
		t.Fatal(link, created, err)
	}
	_, created, err = h.Server.store.CanonicalWorkItemBlockTx(ctx, tx, p, h.ItemID, second, "blocks", true, "work_item")
	if err != nil || created {
		t.Fatal(created, err)
	}
	check := func(err error, status int) {
		t.Helper()
		var rule store.RuleError
		if !errors.As(err, &rule) || rule.Status != status {
			t.Fatalf("want status %d got %v", status, err)
		}
	}
	_, _, err = h.Server.store.CanonicalWorkItemBlockTx(ctx, tx, p, h.ItemID, second, "blocks", false, "work_item")
	check(err, 409)
	_, _, err = h.Server.store.CanonicalWorkItemBlockTx(ctx, tx, p, second, h.ItemID, "blocks", false, "work_item")
	check(err, 409)
	_, _, err = h.Server.store.CanonicalWorkItemBlockTx(ctx, tx, p, h.ItemID, h.ItemID, "blocks", false, "work_item")
	check(err, 422)
	var otherProject, otherItem, outsider string
	if err = tx.QueryRow(ctx, `INSERT INTO projects(id,name,key,status,owner_id) VALUES(gen_random_uuid(),'other','OTHER','active',$1::uuid) RETURNING id::text`, h.UserID).Scan(&otherProject); err != nil {
		t.Fatal(err)
	}
	if err = tx.QueryRow(ctx, `INSERT INTO work_items(id,title,type,status,priority,clarification_questions,project_id,reporter_id) VALUES(gen_random_uuid(),'cross project','task','needs_triage','medium','[]'::json,$1::uuid,$2::uuid) RETURNING id::text`, otherProject, h.UserID).Scan(&otherItem); err != nil {
		t.Fatal(err)
	}
	_, _, err = h.Server.store.CanonicalWorkItemBlockTx(ctx, tx, authz.Principal{UserID: h.UserID, IsAdmin: true}, h.ItemID, otherItem, "blocks", false, "work_item")
	check(err, 422)
	if err = tx.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),'tx-outsider','tx-outsider@test',true,'member') RETURNING id::text`).Scan(&outsider); err != nil {
		t.Fatal(err)
	}
	_, _, err = h.Server.store.CanonicalWorkItemBlockTx(ctx, tx, authz.Principal{UserID: outsider}, h.ItemID, second, "blocks", true, "work_item")
	if err == nil {
		t.Fatal("creation bypassed visibility")
	}
	_, err = h.Server.store.DeleteCanonicalWorkItemBlockTx(ctx, tx, authz.Principal{UserID: outsider}, link["id"].(string), "work_item")
	if err == nil {
		t.Fatal("deletion bypassed visibility")
	}
	if _, err = h.Server.store.DeleteCanonicalWorkItemBlockTx(ctx, tx, p, link["id"].(string), "work_item"); err != nil {
		t.Fatal(err)
	}
	var audits int
	if err = tx.QueryRow(ctx, `SELECT count(*) FROM audit_logs WHERE user_id=$1::uuid AND action IN('work_item.link_add','work_item.link_remove')`, h.UserID).Scan(&audits); err != nil || audits != 2 {
		t.Fatal(audits, err)
	}
	if err = tx.Rollback(ctx); err != nil {
		t.Fatal(err)
	}
	if err = h.Pool.QueryRow(ctx, `SELECT count(*) FROM audit_logs WHERE user_id=$1::uuid AND action IN('work_item.link_add','work_item.link_remove')`, h.UserID).Scan(&audits); err != nil || audits != 0 {
		t.Fatal("audit escaped transaction", audits, err)
	}
}
