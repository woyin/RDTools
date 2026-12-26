package store

import (
	"context"
	"math"
	"os"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/testdb"
)

func aiFinOpsTestStore(t *testing.T) (*Store, context.Context) {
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
	db, err := Open(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(db.Close)
	return db, ctx
}

func aiFinOpsSeedProject(t *testing.T, db *Store, ctx context.Context, key string) (userID, projectID, itemID string) {
	t.Helper()
	if err := db.pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),$1,$2,true,'member') RETURNING id::text`, "finops-"+key, "finops-"+key+"@example.test").Scan(&userID); err != nil {
		t.Fatal(err)
	}
	if err := db.pool.QueryRow(ctx, `INSERT INTO projects(id,key,name,status,owner_id) VALUES(gen_random_uuid(),$1,$2,'active',$3::uuid) RETURNING id::text`, "F"+key, "FinOps "+key, userID).Scan(&projectID); err != nil {
		t.Fatal(err)
	}
	if _, err := db.pool.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'owner')`, projectID, userID); err != nil {
		t.Fatal(err)
	}
	if err := db.pool.QueryRow(ctx, `INSERT INTO work_items(id,project_id,title,type,status,priority,number,reporter_id,clarification_questions) VALUES(gen_random_uuid(),$1::uuid,'完成事项','task','done','high',1,$2::uuid,'[]'::json) RETURNING id::text`, projectID, userID).Scan(&itemID); err != nil {
		t.Fatal(err)
	}
	return userID, projectID, itemID
}

func aiFinOpsSeedUsage(t *testing.T, db *Store, ctx context.Context, projectID, key string, tokens int, cost *float64, status string) {
	t.Helper()
	if _, err := db.pool.Exec(ctx, `INSERT INTO ai_usage_records(id,call_id,project_id,task_type,provider,model,prompt_version,total_tokens,cost_usd,measurement_status,allocation_status,outcome_status) VALUES(gen_random_uuid(),$1,$2::uuid,'report.draft','openai','gpt-4o-mini','v1',$3,$4,$5,'allocated','success')`, "call-"+key, projectID, tokens, cost, status); err != nil {
		t.Fatal(err)
	}
}

func aiFinOpsSeedDraft(t *testing.T, db *Store, ctx context.Context, projectID, userID, key string, accepted bool) {
	t.Helper()
	var draftID string
	if err := db.pool.QueryRow(ctx, `INSERT INTO ai_drafts(id,project_id,kind,created_by,payload_schema_version,payload,revision,prompt_version,status) VALUES(gen_random_uuid(),$1::uuid,'project_report',$2::uuid,1,'{}'::json,1,'project-report.v1','pending') RETURNING id::text`, projectID, userID).Scan(&draftID); err != nil {
		t.Fatal(err)
	}
	if _, err := db.pool.Exec(ctx, `INSERT INTO ai_draft_adoptions(id,draft_id,operation_id,request_hash,decision,decided_by) VALUES(gen_random_uuid(),$1::uuid,$2,'hash',$3,$4::uuid)`, draftID, "op-"+key, accepted, userID); err != nil {
		t.Fatal(err)
	}
}

func aiFinOpsApprox(t *testing.T, name string, got *float64, want float64) {
	t.Helper()
	if got == nil {
		t.Fatalf("%s = nil, want %v", name, want)
	}
	if math.Abs(*got-want) > 0.0001 {
		t.Fatalf("%s = %v, want %v", name, *got, want)
	}
}

func TestAIFinOpsReportPG(t *testing.T) {
	db, ctx := aiFinOpsTestStore(t)
	userID, projectID, itemID := aiFinOpsSeedProject(t, db, ctx, "a")
	p := authz.Principal{UserID: userID}

	// 1. No usage rows -> cost_status=no_data and no silent zeros for cost.
	empty, err := db.GetProjectAIFinOpsReport(ctx, p, projectID, 30)
	if err != nil {
		t.Fatal(err)
	}
	if empty.CostStatus != FinOpsCostStatusNoData || empty.EstimatedCostUSD != nil {
		t.Fatalf("empty window: status=%s cost=%v", empty.CostStatus, empty.EstimatedCostUSD)
	}
	if empty.AdoptionRatePct != nil || empty.LaborCostUSD != nil || empty.SavedHours != nil || empty.NetBenefitUSD != nil || empty.ROIPct != nil || empty.CostPerCompletedItemUSD != nil {
		t.Fatalf("empty window must not fabricate zero figures: %+v", empty)
	}

	// 2. Mixed measured / unmeasured usage -> cost_status=unknown, only measured cost summed.
	known := 1.5
	aiFinOpsSeedUsage(t, db, ctx, projectID, "a1", 100, &known, "measured")
	aiFinOpsSeedUsage(t, db, ctx, projectID, "a2", 50, nil, "unmeasured")
	aiFinOpsSeedDraft(t, db, ctx, projectID, userID, "a1", true)
	aiFinOpsSeedDraft(t, db, ctx, projectID, userID, "a2", false)
	for _, effort := range []struct {
		hours  float64
		source string
	}{{4, "manual"}, {6, "manual"}, {2, "rework"}} {
		if _, err := db.CreateAIEffortInput(ctx, p, userID, AIEffortInput{ProjectID: projectID, WorkItemID: &itemID, Hours: effort.hours, Source: effort.source, OccurredOn: "2026-12-20"}); err != nil {
			t.Fatal(err)
		}
	}
	report, err := db.GetProjectAIFinOpsReport(ctx, p, projectID, 30)
	if err != nil {
		t.Fatal(err)
	}
	if report.CostStatus != FinOpsCostStatusUnknown {
		t.Fatalf("cost_status = %s, want unknown", report.CostStatus)
	}
	if report.TotalAITokens != 150 {
		t.Fatalf("tokens = %d, want 150", report.TotalAITokens)
	}
	aiFinOpsApprox(t, "estimated_cost_usd", report.EstimatedCostUSD, 1.5)
	if report.DraftsGenerated != 2 || report.DraftsAdopted != 1 {
		t.Fatalf("drafts = %d/%d", report.DraftsGenerated, report.DraftsAdopted)
	}
	aiFinOpsApprox(t, "adoption_rate_pct", report.AdoptionRatePct, 50)
	if report.CompletedWorkItems != 1 {
		t.Fatalf("completed = %d", report.CompletedWorkItems)
	}
	if report.LaborHours != 12 || report.ReworkHours != 2 || report.EffortInputCount != 3 {
		t.Fatalf("labour = %v rework = %v count = %d", report.LaborHours, report.ReworkHours, report.EffortInputCount)
	}
	if report.LaborCostUSD != nil || report.ReworkCostUSD != nil || report.NetBenefitUSD != nil || report.ROIPct != nil {
		t.Fatalf("unset rate must keep cost/benefit null: %+v", report)
	}
	aiFinOpsApprox(t, "saved_hours", report.SavedHours, 6)

	// 3. Rate set -> labour/rework cost and saved benefit computed; unknown cost keeps net/roi null.
	rate := 100.0
	saved, err := db.SetProjectBenefitRate(ctx, p, projectID, &rate)
	if err != nil || saved == nil || *saved != 100 {
		t.Fatalf("set rate: %v %v", saved, err)
	}
	report, err = db.GetProjectAIFinOpsReport(ctx, p, projectID, 30)
	if err != nil {
		t.Fatal(err)
	}
	aiFinOpsApprox(t, "benefit_hourly_rate_usd", report.BenefitHourlyRateUSD, 100)
	aiFinOpsApprox(t, "labor_cost_usd", report.LaborCostUSD, 1200)
	aiFinOpsApprox(t, "rework_cost_usd", report.ReworkCostUSD, 200)
	aiFinOpsApprox(t, "saved_hours", report.SavedHours, 6)
	if report.NetBenefitUSD != nil || report.ROIPct != nil || report.CostPerCompletedItemUSD != nil {
		t.Fatalf("unknown cost must keep net/roi/cost-per-item null: %+v", report)
	}

	// 4. All-measured window -> known cost, cost per completed item, net benefit and ROI.
	if _, err := db.pool.Exec(ctx, `DELETE FROM ai_usage_records WHERE project_id=$1::uuid AND cost_usd IS NULL`, projectID); err != nil {
		t.Fatal(err)
	}
	report, err = db.GetProjectAIFinOpsReport(ctx, p, projectID, 30)
	if err != nil {
		t.Fatal(err)
	}
	if report.CostStatus != FinOpsCostStatusKnown {
		t.Fatalf("cost_status = %s, want known", report.CostStatus)
	}
	aiFinOpsApprox(t, "cost_per_completed_item_usd", report.CostPerCompletedItemUSD, 1.5)
	aiFinOpsApprox(t, "net_benefit_usd", report.NetBenefitUSD, 598.5)
	aiFinOpsApprox(t, "roi_pct", report.ROIPct, 39900)

	// 5. Rate cleared back to unknown.
	if _, err := db.SetProjectBenefitRate(ctx, p, projectID, nil); err != nil {
		t.Fatal(err)
	}
	if got, err := db.GetProjectBenefitRate(ctx, p, projectID); err != nil || got != nil {
		t.Fatalf("cleared rate: %v %v", got, err)
	}
}

func TestAIEffortInputValidationPG(t *testing.T) {
	db, ctx := aiFinOpsTestStore(t)
	userID, projectID, itemID := aiFinOpsSeedProject(t, db, ctx, "b")
	_, otherProject, _ := aiFinOpsSeedProject(t, db, ctx, "c")
	p := authz.Principal{UserID: userID}

	created, err := db.CreateAIEffortInput(ctx, p, userID, AIEffortInput{ProjectID: projectID, WorkItemID: &itemID, Hours: 3.555, OccurredOn: "2026-12-01", Note: " 初审 "})
	if err != nil {
		t.Fatal(err)
	}
	if created.Hours != 3.56 || created.Source != AIEffortSourceManual || created.Note != "初审" || created.CreatedBy == nil {
		t.Fatalf("created = %+v", created)
	}
	for name, in := range map[string]AIEffortInput{
		"zero hours":     {ProjectID: projectID, Hours: 0, OccurredOn: "2026-12-01"},
		"too many hours": {ProjectID: projectID, Hours: 1001, OccurredOn: "2026-12-01"},
		"bad date":       {ProjectID: projectID, Hours: 1, OccurredOn: "2026/12/01"},
		"foreign item":   {ProjectID: projectID, WorkItemID: &itemID, Hours: 1, OccurredOn: "2026-12-01"},
		"long source":    {ProjectID: projectID, Hours: 1, OccurredOn: "2026-12-01", Source: "0123456789012345678901234567890123456789"},
	} {
		if name == "foreign item" {
			in.ProjectID = otherProject
		}
		if _, err := db.CreateAIEffortInput(ctx, p, userID, in); err == nil {
			t.Fatalf("%s: expected validation error", name)
		}
	}
	listed, err := db.ListAIEffortInputs(ctx, p, projectID, AIEffortInputFilter{From: "2026-12-01", To: "2026-12-31", Limit: 10})
	if err != nil || len(listed) != 1 {
		t.Fatalf("list: %v %v", listed, err)
	}
	if _, err := db.ListAIEffortInputs(ctx, p, projectID, AIEffortInputFilter{Limit: 201}); err == nil {
		t.Fatal("limit above 200 must be rejected")
	}
	updated, err := db.UpdateAIEffortInput(ctx, p, created.ID, AIEffortInput{Hours: 2, OccurredOn: "2026-12-02", Source: "rework", Note: "返工"})
	if err != nil || updated.Hours != 2 || updated.Source != "rework" || updated.WorkItemID != nil || updated.OccurredOn != "2026-12-02" {
		t.Fatalf("updated = %+v err=%v", updated, err)
	}
	if err := db.DeleteAIEffortInput(ctx, p, created.ID); err != nil {
		t.Fatal(err)
	}
	if err := db.DeleteAIEffortInput(ctx, p, created.ID); err == nil {
		t.Fatal("deleting a missing input must fail")
	}
}
