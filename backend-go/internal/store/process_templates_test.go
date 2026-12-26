package store

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/woyin/RDTools/backend-go/internal/testdb"
)

func openFreshStore(t *testing.T) (*Store, *pgxpool.Pool) {
	t.Helper()
	raw := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if raw == "" {
		t.Skip("RDTOOLS_TEST_DATABASE_URL required")
	}
	ctx := context.Background()
	dsn, cleanup, err := testdb.Fresh(ctx, raw)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if e := cleanup(ctx); e != nil {
			t.Error(e)
		}
	})
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	s, err := Open(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(s.Close)
	return s, pool
}

func TestProcessTemplatesStorePG(t *testing.T) {
	s, _ := openFreshStore(t)
	ctx := context.Background()
	list, err := s.ListProcessTemplates(ctx, true)
	if err != nil {
		t.Fatal(err)
	}
	if len(list) != 4 {
		t.Fatalf("seeded process templates=%d want 4", len(list))
	}
	var first map[string]any
	if err := json.Unmarshal(list[0], &first); err != nil {
		t.Fatal(err)
	}
	if first["is_system"] != true || first["version"] != float64(1) {
		t.Fatalf("first seed=%v", first)
	}
	name := "存储层模板"
	methodology := "scrum"
	stages := []map[string]any{{"name": "阶段一", "stage_type": "analysis", "sort_order": 10, "gate_role": "admin"}}
	gate := map[string]any{"enforce_on_done": false}
	body, err := s.CreateProcessTemplate(ctx, ProcessTemplateInput{Name: &name, Methodology: &methodology, Stages: &stages, GateConfig: &gate}, "")
	if err != nil {
		t.Fatal(err)
	}
	var created map[string]any
	if err := json.Unmarshal(body, &created); err != nil {
		t.Fatal(err)
	}
	id := created["id"].(string)
	if created["version"] != float64(1) || created["is_system"] != false {
		t.Fatalf("created=%v", created)
	}
	if _, err := s.CreateProcessTemplate(ctx, ProcessTemplateInput{Name: &name, Methodology: &methodology}, ""); err == nil {
		t.Fatal("duplicate name should fail")
	} else {
		var rule RuleError
		if !errors.As(err, &rule) || rule.Status != 409 {
			t.Fatalf("duplicate error=%v", err)
		}
	}
	record, err := s.LoadProcessTemplate(ctx, id)
	if err != nil {
		t.Fatal(err)
	}
	if len(record.Stages) != 1 || record.Stages[0]["gate_role"] != "admin" || record.IsActive != true {
		t.Fatalf("record=%+v", record)
	}
	description := "更新描述"
	updated, err := s.UpdateProcessTemplate(ctx, id, ProcessTemplateInput{Description: &description})
	if err != nil {
		t.Fatal(err)
	}
	var updatedBody map[string]any
	if err := json.Unmarshal(updated, &updatedBody); err != nil {
		t.Fatal(err)
	}
	if updatedBody["version"] != float64(2) || updatedBody["description"] != "更新描述" {
		t.Fatalf("updated=%v", updatedBody)
	}
	// System templates reject update and delete with 409.
	systemID := first["id"].(string)
	if _, err := s.UpdateProcessTemplate(ctx, systemID, ProcessTemplateInput{Description: &description}); err == nil {
		t.Fatal("system update should fail")
	} else {
		var rule RuleError
		if !errors.As(err, &rule) || rule.Status != 409 {
			t.Fatalf("system update error=%v", err)
		}
	}
	if err := s.DeleteProcessTemplate(ctx, systemID); err == nil {
		t.Fatal("system delete should fail")
	} else {
		var rule RuleError
		if !errors.As(err, &rule) || rule.Status != 409 {
			t.Fatalf("system delete error=%v", err)
		}
	}
	if err := s.DeleteProcessTemplate(ctx, id); err != nil {
		t.Fatal(err)
	}
	if _, err := s.GetProcessTemplate(ctx, id); !errors.Is(err, ErrNotFound) {
		t.Fatalf("deleted get error=%v", err)
	}
	if err := s.DeleteProcessTemplate(ctx, id); !errors.Is(err, ErrNotFound) {
		t.Fatalf("delete missing error=%v", err)
	}
	preview, err := s.PreviewProjectTemplate(ctx, "20261224-0047-4000-8000-000000000001")
	if err != nil {
		t.Fatal(err)
	}
	if preview["template_type"] != "waterfall" || len(preview["workflow_statuses"].([]map[string]any)) != 7 {
		t.Fatalf("preview=%v", preview)
	}
	if _, err := s.PreviewProjectTemplate(ctx, "00000000-0000-0000-0000-000000000000"); !errors.Is(err, ErrTemplateUnavailable) {
		t.Fatalf("preview missing error=%v", err)
	}
}
