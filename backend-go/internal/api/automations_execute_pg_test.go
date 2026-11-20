package api

import (
	"context"
	"strings"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/scheduler"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestAIAutomationExecutionPG(t *testing.T) {
	h := wikiHarness(t)
	ctx := context.Background()
	t.Cleanup(func() {
		for _, query := range []string{
			`DELETE FROM automation_runs WHERE rule_id IN(SELECT id FROM automation_rules WHERE project_id=$1::uuid)`,
			`DELETE FROM automation_rules WHERE project_id=$1::uuid`, `DELETE FROM ai_usage_records WHERE project_id=$1::uuid`,
			`DELETE FROM execution_jobs WHERE project_id=$1::uuid`,
		} {
			if _, err := h.Pool.Exec(ctx, query, h.ProjectID); err != nil {
				t.Error(err)
			}
		}
	})
	outputs := map[string]string{
		"requirement_refinement": `{"suggestions":{"title":{"value":"新标题","certainty":"fact","reason":"原文"}},"clarification_questions":[]}`,
		"weekly_report":          `{"summary":"报告自 {{period.start}} 开始。","highlights":[],"risks":[],"next_steps":[]}`,
	}
	for _, trigger := range []string{"work_item_updated", "weekly_schedule"} {
		kind := "requirement_refinement"
		if trigger == "weekly_schedule" {
			kind = "weekly_report"
		}
		if _, err := h.Pool.Exec(ctx, `INSERT INTO automation_rules (id,project_id,name,trigger,action,action_config,is_active,created_by_id) VALUES(gen_random_uuid(),$1::uuid,$2,$3,'generate_ai_draft',$4,true,$5::uuid)`, h.ProjectID, kind, trigger, `{"kind":"`+kind+`"}`, h.UserID); err != nil {
			t.Fatal(err)
		}
		tx, err := h.Pool.Begin(ctx)
		if err != nil {
			t.Fatal(err)
		}
		defer tx.Rollback(ctx)
		if trigger == "weekly_schedule" {
			if _, err = scheduler.TickTx(ctx, tx, time.Date(2026, 11, 23, 9, 0, 0, 0, time.UTC), 0); err != nil {
				t.Fatal(err)
			}
		} else {
			if n, err := store.EnqueueWorkItemAutomationTx(ctx, tx, &h.ProjectID, h.ItemID, 1, trigger, "http"); err != nil || n != 1 {
				t.Fatal(n, err)
			}
		}
		if err = tx.Commit(ctx); err != nil {
			t.Fatal(err)
		}
		var job, key string
		var raw []byte
		if err = h.Pool.QueryRow(ctx, `SELECT id::text,idempotency_key,payload FROM execution_jobs WHERE project_id=$1::uuid AND payload->>'trigger'=$2`, h.ProjectID, trigger).Scan(&job, &key, &raw); err != nil {
			t.Fatal(err)
		}
		tx, err = h.Pool.Begin(ctx)
		if err != nil {
			t.Fatal(err)
		}
		defer tx.Rollback(ctx)
		calls := 0
		generate := func(_ context.Context, messages []ai.Message, _ int) (ai.Completion, error) {
			calls++
			if kind == "weekly_report" && calls == 1 {
				return ai.Completion{Content: `{"summary":"进度达到 99%"}`}, nil
			}
			if kind == "weekly_report" && len(messages) != 2 {
				t.Error("repair prompt missing")
			}
			tokens := 30
			return ai.Completion{Content: outputs[kind], Usage: ai.Usage{TotalTokens: &tokens}}, nil
		}
		outcome, err := h.Server.store.ExecuteAIAutomationTx(ctx, tx, job, h.ProjectID, key, raw, generate, "openai", "gpt-4o-mini")
		if err != nil || outcome.Status != "success" {
			t.Fatal(kind, outcome, err)
		}
		if err = tx.Commit(ctx); err != nil {
			t.Fatal(err)
		}
		var draftKind, payload string
		if err = h.Pool.QueryRow(ctx, `SELECT d.kind,d.payload::text FROM automation_runs r JOIN ai_drafts d ON d.id=r.draft_id WHERE r.job_id=$1::uuid AND r.status='success'`, job).Scan(&draftKind, &payload); err != nil {
			t.Fatal(err)
		}
		if kind == "weekly_report" {
			if calls != 2 || draftKind != "project_report" || !strings.Contains(payload, "报告自 2026-11-16 开始") {
				t.Fatal(calls, draftKind, payload)
			}
		} else if calls != 1 || draftKind != kind || !strings.Contains(payload, "新标题") {
			t.Fatal(calls, draftKind, payload)
		}
		if n := h.count(t, "ai_usage_records", "job_id=$1", job); n != calls {
			t.Fatal(n, calls)
		}
	}
}
