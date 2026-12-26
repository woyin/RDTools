package api

// B6 试点合成验收（离线优先，真实提供方显式 opt-in）。
//
// 该测试只使用本轮隔离 PostgreSQL 临时库（RDTOOLS_TEST_DATABASE_URL，由
// testdb.Fresh 克隆迁移后的模板），写入的是固定合成数据集，不读取任何真实
// 用户/团队/仓库数据。它验证试点验收所需的全部口径：
//   团队基线（baseline vs pilot、周期中位数/P90、返工率、干净 PR 率、AI 采纳率、
//   等长窗口完整性、小样本告警、不可作因果结论）
//   周期时间（/metrics cycle-time 与 work_item 周期）
//   返工（PR 14 天返工率与成熟期）
//   缺陷（defect-metrics 总量与平均解决天数）
//   成本（AI 用量实测费用，未知费用不冒充零）
//   人工投入（ai_effort_inputs 工时、人工成本、返工成本）
//   每成功任务口径（cost_per_completed_item_usd = 实测成本 / 已完成事项数）
//   报告生成（pilot 报告草稿：指标占位符渲染、人工复核、发布）
//
// 提供方模式由 PILOT_ACCEPTANCE_MODE 控制：
//   - offline（默认）：只连本机回环 httptest stub，不发起任何外网请求。
//   - real-provider：仅当 PILOT_ACCEPTANCE_ALLOW_REAL_PROVIDER=1 时允许，且必须
//     显式提供 RDTOOLS_AI__OPENAI__API_BASE / _API_KEY / _MODEL，会产生一次真实
//     付费调用。默认模式从不读取这些变量。

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/config"
	"github.com/woyin/RDTools/backend-go/internal/execution"
)

const pilotAcceptanceDefaultReportPath = "/tmp/pilot-acceptance-report.json"

func TestPilotAcceptancePG(t *testing.T) {
	mode := strings.ToLower(strings.TrimSpace(os.Getenv("PILOT_ACCEPTANCE_MODE")))
	if mode == "" {
		mode = "offline"
	}
	if mode != "offline" && mode != "real-provider" {
		t.Fatalf("PILOT_ACCEPTANCE_MODE must be offline or real-provider, got %q", mode)
	}

	// The offline stub always answers with placeholder-only narrative so the
	// report validation path (no bare numbers) is exercised end to end.
	const stubNarrative = `{"summary":"试点期每成功任务成本 {{metrics.finops.cost_per_completed_item_usd}}，完成事项 {{metrics.finops.completed_work_items}}，缺陷总数 {{metrics.defects.total}}","highlights":[],"risks":[],"next_steps":[]}`
	var upstreamHits atomic.Int32
	var settings config.AISettings
	providerHost := "loopback-stub"
	switch mode {
	case "offline":
		upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			upstreamHits.Add(1)
			_, _ = io.ReadAll(r.Body)
			w.Header().Set("Content-Type", "application/json")
			_ = json.NewEncoder(w).Encode(map[string]any{
				"id": "pilot-acceptance-stub",
				"choices": []any{map[string]any{
					"message":       map[string]string{"content": stubNarrative},
					"finish_reason": "stop",
				}},
				"usage": map[string]int{"prompt_tokens": 8, "completion_tokens": 3, "total_tokens": 11},
			})
		}))
		t.Cleanup(upstream.Close)
		parsed, err := url.Parse(upstream.URL)
		if err != nil || parsed.Hostname() != "127.0.0.1" {
			t.Fatalf("offline stub must bind loopback only: %v %v", upstream.URL, err)
		}
		settings = openAISettings("pilot-acceptance-stub-key", "gpt-4o-mini", upstream.URL)
	case "real-provider":
		if os.Getenv("PILOT_ACCEPTANCE_ALLOW_REAL_PROVIDER") != "1" {
			t.Fatalf("real-provider mode is opt-in: set PILOT_ACCEPTANCE_ALLOW_REAL_PROVIDER=1 (one paid provider call will be made)")
		}
		base := strings.TrimSpace(os.Getenv("RDTOOLS_AI__OPENAI__API_BASE"))
		key := strings.TrimSpace(os.Getenv("RDTOOLS_AI__OPENAI__API_KEY"))
		model := strings.TrimSpace(os.Getenv("RDTOOLS_AI__OPENAI__MODEL"))
		if base == "" || key == "" || model == "" {
			t.Fatalf("real-provider mode requires RDTOOLS_AI__OPENAI__API_BASE, RDTOOLS_AI__OPENAI__API_KEY and RDTOOLS_AI__OPENAI__MODEL")
		}
		parsed, err := url.Parse(base)
		if err != nil || parsed.Hostname() == "" {
			t.Fatalf("invalid RDTOOLS_AI__OPENAI__API_BASE")
		}
		providerHost = parsed.Hostname()
		settings = openAISettings(key, model, base)
	}

	h := newAICorePG(t, settings)
	mux := http.NewServeMux()
	h.Server.RegisterAIGovernanceRoutes(mux)
	h.Server.RegisterMetricsRoutes(mux)
	h.Server.RegisterDefectAnalysisRoutes(mux)
	h.Server.RegisterAIFinOpsRoutes(mux)
	h.Server.RegisterAIRemainingRoutes(mux)
	h.Handler = mux
	h.setSettings(t, `{"monthly_token_budget":1000000}`)
	ctx := context.Background()

	do := func(method, path string, body any) *httptest.ResponseRecorder {
		return customFieldsRequest(h, h.Token, method, path, body)
	}
	decode := func(w *httptest.ResponseRecorder) map[string]any {
		t.Helper()
		out := map[string]any{}
		if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
			t.Fatalf("decode %s: %v", w.Body.String(), err)
		}
		return out
	}
	mustExec := func(label, query string, args ...any) {
		t.Helper()
		if _, err := h.Pool.Exec(ctx, query, args...); err != nil {
			t.Fatalf("%s: %v", label, err)
		}
	}
	num := func(label string, got any, want float64) {
		t.Helper()
		value, ok := got.(float64)
		if !ok || value < want-0.005 || value > want+0.005 {
			t.Fatalf("%s = %v, want %v", label, got, want)
		}
	}
	str := func(label string, got any, want string) {
		t.Helper()
		if got != want {
			t.Fatalf("%s = %v, want %q", label, got, want)
		}
	}

	// ---------------------------------------------------------------------
	// 1. 固定合成数据集（相对当前 UTC 日期，确定可重复）
	// ---------------------------------------------------------------------
	now := time.Now().UTC()
	today := now.Truncate(24 * time.Hour)
	const windowDays = 30
	pilotDate := today.AddDate(0, 0, -windowDays) // 基线 [T-60,T-30)，试点 [T-30,T)
	suffix := strings.ToUpper(harnessSuffix(t)[:6])
	seedTeam := func(name, key string) string {
		t.Helper()
		var id string
		if err := h.Pool.QueryRow(ctx, `INSERT INTO teams (id, name, key, status)
			VALUES (gen_random_uuid(), $1, $2, 'active') RETURNING id::text`, name, key).Scan(&id); err != nil {
			t.Fatalf("seed team %s: %v", name, err)
		}
		return id
	}
	teamA := seedTeam("试点验收团队A", "PA"+suffix)
	teamB := seedTeam("试点验收团队B", "PB"+suffix)

	seedItem := func(teamID, itemType, status string, points any, created, updated time.Time) string {
		t.Helper()
		var id string
		if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items
			(id, title, type, status, priority, clarification_questions, project_id, reporter_id, team_id, story_points, created_at, updated_at)
			VALUES (gen_random_uuid(), $1, $2, $3, 'medium', '[]'::json, $4::uuid, $5::uuid, $6::uuid, $7, $8, $9)
			RETURNING id::text`, "试点验收-"+itemType+"-"+status, itemType, status, h.ProjectID, h.UserID, teamID, points, created, updated).Scan(&id); err != nil {
			t.Fatalf("seed item: %v", err)
		}
		return id
	}
	mustExec("assign harness item", `UPDATE work_items SET team_id=$1::uuid, story_points=2 WHERE id=$2::uuid`, teamA, h.ItemID)
	teamBItem := seedItem(teamB, "story", "in_progress", 2, today.AddDate(0, 0, -20), today.AddDate(0, 0, -20))
	_ = teamBItem

	// PR 数据：团队A 基线 5 条（成熟），试点 5 条（成熟）；团队B 基线 1 条（小样本）。
	// 周期（小时）基线 [4,4,5,6,8] 中位数 5 / P90 8；试点 [5,5,6,7,9] 中位数 6 / P90 9。
	// 返工行数基线 20/500=4%，试点 30/500=6%；干净 PR 率均 3/5=60%；AI 采纳 2/5=40% 与 3/5=60%。
	prNumber := 500
	seedPR := func(itemID string, ai bool, opened, merged time.Time, lines, rework int) {
		t.Helper()
		prNumber++
		mustExec(fmt.Sprintf("seed PR %d", prNumber), `INSERT INTO pr_review_metrics
			(id, project_id, work_item_id, repository_name, pr_number, state, opened_at, merged_at, lines_changed, rework_lines_14d, ai_assisted)
			VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'pilot-acceptance-synthetic', $3, 'merged', $4, $5, $6, $7, $8)`,
			h.ProjectID, itemID, prNumber, opened, merged, lines, rework, ai)
	}
	baselineCycles := []float64{4, 4, 5, 6, 8}
	baselineAI := []bool{true, false, true, false, false}
	baselineRework := []int{0, 0, 10, 10, 0}
	for i := range baselineCycles {
		merged := today.AddDate(0, 0, -50+i)
		opened := merged.Add(-time.Duration(baselineCycles[i]) * time.Hour)
		seedPR(h.ItemID, baselineAI[i], opened, merged, 100, baselineRework[i])
	}
	pilotCycles := []float64{5, 5, 6, 7, 9}
	pilotAI := []bool{true, true, false, true, false}
	pilotRework := []int{20, 0, 10, 0, 0}
	for i := range pilotCycles {
		merged := today.AddDate(0, 0, -22+i*1) // T-22..T-18，均 <= T-14 成熟
		opened := merged.Add(-time.Duration(pilotCycles[i]) * time.Hour)
		seedPR(h.ItemID, pilotAI[i], opened, merged, 100, pilotRework[i])
	}
	teamBMerged := today.AddDate(0, 0, -45)
	seedPR(teamBItem, false, teamBMerged.Add(-2*time.Hour), teamBMerged, 40, 0)

	// 缺陷 3 个（2 closed + 1 done），解决天数 10/6/2 → 平均 6.0。
	seedItem(teamA, "bug", "closed", 1, today.AddDate(0, 0, -10), today)
	seedItem(teamA, "bug", "closed", 1, today.AddDate(0, 0, -6), today)
	seedItem(teamA, "bug", "done", 1, today.AddDate(0, 0, -2), today)
	// 2 个已完成事项（周期 4h 与 6h，来自审计状态变更）。
	done1 := seedItem(teamA, "story", "done", 3, today.AddDate(0, 0, -6), today.AddDate(0, 0, -5))
	done2 := seedItem(teamA, "story", "done", 3, today.AddDate(0, 0, -5), today.AddDate(0, 0, -4))
	seedStatus := func(itemID, status string, at time.Time) {
		t.Helper()
		mustExec("seed status audit", `INSERT INTO audit_logs(id,user_id,action,entity_type,entity_id,changes,created_at)
			VALUES (gen_random_uuid(),$1::uuid,'status_changed','work_item',$2,$3::json,$4)`,
			h.UserID, itemID, fmt.Sprintf(`{"new_value":%q}`, status), at)
	}
	seedStatus(done1, "in_progress", today.AddDate(0, 0, -5).Add(9*time.Hour))
	seedStatus(done1, "done", today.AddDate(0, 0, -5).Add(13*time.Hour))
	seedStatus(done2, "in_progress", today.AddDate(0, 0, -4).Add(8*time.Hour))
	seedStatus(done2, "done", today.AddDate(0, 0, -4).Add(14*time.Hour))

	// 人工工时（报告 work_hours 段）：3h + 2.5h = 5.5h。
	mustExec("seed time logs", `INSERT INTO time_logs(id,work_item_id,user_id,hours,logged_date,activity_type) VALUES
		(gen_random_uuid(),$1::uuid,$2::uuid,3,$3::date,'development'),
		(gen_random_uuid(),$4::uuid,$2::uuid,2.5,$5::date,'review')`,
		done1, h.UserID, today.AddDate(0, 0, -5).Format(time.DateOnly), done2, today.AddDate(0, 0, -4).Format(time.DateOnly))

	// AI 用量：2 条已实测费用（2.5 + 1.5 = 4.0 USD，1500 tokens）。
	mustExec("seed ai usage", `INSERT INTO ai_usage_records
		(id,call_id,project_id,task_type,provider,model,prompt_version,total_tokens,cost_usd,measurement_status,allocation_status,outcome_status) VALUES
		(gen_random_uuid(),'pilot-acc-1',$1::uuid,'report.draft','openai','gpt-4o-mini','v1',1000,2.5,'measured','allocated','success'),
		(gen_random_uuid(),'pilot-acc-2',$1::uuid,'report.draft','openai','gpt-4o-mini','v1',500,1.5,'measured','allocated','success')`, h.ProjectID)

	// 2 份草稿、1 份被采纳 → 采纳率 50%。
	draftIDs := []string{}
	for i := 0; i < 2; i++ {
		var id string
		if err := h.Pool.QueryRow(ctx, `INSERT INTO ai_drafts
			(id,project_id,created_by,kind,payload_schema_version,payload,revision,prompt_version,status)
			VALUES (gen_random_uuid(),$1::uuid,$2::uuid,'project_report',1,'{}'::json,1,'v1','pending') RETURNING id::text`,
			h.ProjectID, h.UserID).Scan(&id); err != nil {
			t.Fatalf("seed ai_drafts: %v", err)
		}
		draftIDs = append(draftIDs, id)
	}
	mustExec("seed adoption", `INSERT INTO ai_draft_adoptions(id,draft_id,operation_id,request_hash,decision,decided_by)
		VALUES (gen_random_uuid(),$1::uuid,'pilot-acc-adopt-1','hash',true,$2::uuid)`, draftIDs[0], h.UserID)

	// 人工投入（通过真实接口写入）：人工 4h + 返工 2h；费率 50 USD/h。
	todayText := today.Format(time.DateOnly)
	effort := do("POST", "/api/v1/projects/"+h.ProjectID+"/ai-effort-inputs", map[string]any{
		"work_item_id": h.ItemID, "hours": 4, "occurred_on": todayText, "note": "试点人工投入",
	})
	if effort.Code != http.StatusCreated {
		t.Fatalf("create effort input: %d %s", effort.Code, effort.Body.String())
	}
	reworkEffort := do("POST", "/api/v1/projects/"+h.ProjectID+"/ai-effort-inputs", map[string]any{
		"hours": 2, "occurred_on": todayText, "source": "rework",
	})
	if reworkEffort.Code != http.StatusCreated {
		t.Fatalf("create rework effort input: %d %s", reworkEffort.Code, reworkEffort.Body.String())
	}
	if rate := do("PUT", "/api/v1/enterprise/projects/"+h.ProjectID+"/ai-finops/rate", map[string]any{"benefit_hourly_rate_usd": 50}); rate.Code != http.StatusOK {
		t.Fatalf("set benefit rate: %d %s", rate.Code, rate.Body.String())
	}

	summary := map[string]any{
		"mode":          mode,
		"provider_host": providerHost,
		"pilot_date":    pilotDate.Format(time.DateOnly),
		"window_days":   windowDays,
		"synthetic":     true,
		"dataset": map[string]any{
			"team_baseline_prs": 5, "team_pilot_prs": 5, "team_small_sample_prs": 1,
			"defects": 3, "completed_work_items": 5, "time_log_hours": 5.5,
			"ai_measured_cost_usd": 4.0, "ai_tokens": 1500, "effort_hours": 6, "rework_hours": 2,
		},
	}

	// ---------------------------------------------------------------------
	// 2. 团队基线（等长窗口 / 周期 / 返工 / 干净 PR / AI 采纳 / 小样本 / 非因果）
	// ---------------------------------------------------------------------
	baselinePath := "/api/v1/ai-governance/projects/" + h.ProjectID + "/team-baseline?pilot_date=" + pilotDate.Format(time.DateOnly) + "&days=30"
	w := do("GET", baselinePath, nil)
	if w.Code != http.StatusOK {
		t.Fatalf("team-baseline: %d %s", w.Code, w.Body.String())
	}
	root := decode(w)
	str("evidence_type", root["evidence_type"], "observational")
	if root["causal_claim_allowed"] != false {
		t.Fatalf("causal_claim_allowed must be false: %v", root["causal_claim_allowed"])
	}
	if root["window_complete"] != true {
		t.Fatalf("expected complete equal windows: %v", root)
	}
	teams := root["teams"].([]any)
	findTeam := func(teamID string) map[string]any {
		t.Helper()
		for _, raw := range teams {
			team := raw.(map[string]any)
			if team["team_id"] == teamID {
				return team
			}
		}
		t.Fatalf("team %s missing from baseline report", teamID)
		return nil
	}
	findStratum := func(team map[string]any, complexity string) map[string]any {
		t.Helper()
		for _, raw := range team["strata"].([]any) {
			stratum := raw.(map[string]any)
			if stratum["complexity"] == complexity {
				return stratum
			}
		}
		t.Fatalf("stratum %s missing in %v", complexity, team)
		return nil
	}
	small := findStratum(findTeam(teamA), "small")
	baseMetrics := small["baseline"].(map[string]any)
	pilotMetrics := small["pilot"].(map[string]any)
	num("baseline pr_sample_size", baseMetrics["pr_sample_size"], 5)
	num("baseline cycle median", baseMetrics["cycle_time_hours"].(map[string]any)["median"], 5)
	num("baseline cycle p90", baseMetrics["cycle_time_hours"].(map[string]any)["p90"], 8)
	num("baseline rework rate", baseMetrics["rework_rate_pct"], 4)
	num("baseline clean PR rate", baseMetrics["quality_clean_pr_rate_pct"], 60)
	num("baseline ai adoption", baseMetrics["ai_adoption_rate_pct"], 40)
	num("baseline mature rework sample", baseMetrics["rework_mature_sample_size"], 5)
	num("pilot pr_sample_size", pilotMetrics["pr_sample_size"], 5)
	num("pilot cycle median", pilotMetrics["cycle_time_hours"].(map[string]any)["median"], 6)
	num("pilot cycle p90", pilotMetrics["cycle_time_hours"].(map[string]any)["p90"], 9)
	num("pilot rework rate", pilotMetrics["rework_rate_pct"], 6)
	num("pilot clean PR rate", pilotMetrics["quality_clean_pr_rate_pct"], 60)
	num("pilot ai adoption", pilotMetrics["ai_adoption_rate_pct"], 60)
	num("pilot mature rework sample", pilotMetrics["rework_mature_sample_size"], 5)
	comparison := small["comparison"].(map[string]any)
	num("cycle median delta", comparison["cycle_time_median_hours_delta"], 1)
	num("cycle p90 delta", comparison["cycle_time_p90_hours_delta"], 1)
	num("rework delta", comparison["rework_rate_pct_delta"], 2)
	num("clean PR delta", comparison["quality_clean_pr_rate_pct_delta"], 0)
	num("ai adoption delta", comparison["ai_adoption_rate_pct_delta"], 20)
	num("sample size delta", comparison["pr_sample_size_delta"], 0)
	str("interpretation", comparison["interpretation"], "observational_association_not_causation")
	teamBStratum := findStratum(findTeam(teamB), "small")
	num("team B baseline pr_sample_size", teamBStratum["baseline"].(map[string]any)["pr_sample_size"], 1)
	if !strings.Contains(strings.Join(toStrings(root["warnings"]), " "), "small_sample:baseline") {
		t.Fatalf("small sample warning missing: %v", root["warnings"])
	}

	// ---------------------------------------------------------------------
	// 3. 周期时间指标（审计状态变更推导）
	// ---------------------------------------------------------------------
	w = do("GET", "/api/v1/metrics/projects/"+h.ProjectID+"/cycle-time?days=30", nil)
	if w.Code != http.StatusOK {
		t.Fatalf("cycle-time: %d %s", w.Code, w.Body.String())
	}
	cycle := decode(w)
	cycleSummary := cycle["summary"].(map[string]any)
	num("cycle-time count", cycleSummary["count"], 2)
	num("cycle-time avg", cycleSummary["avg"], 5)
	num("cycle-time p50", cycleSummary["p50"], 5)

	// ---------------------------------------------------------------------
	// 4. 缺陷指标
	// ---------------------------------------------------------------------
	w = do("GET", "/api/v1/defect-analysis/projects/"+h.ProjectID+"/defect-metrics", nil)
	if w.Code != http.StatusOK {
		t.Fatalf("defect-metrics: %d %s", w.Code, w.Body.String())
	}
	defects := decode(w)
	num("total_defects", defects["total_defects"], 3)
	num("resolved_defects", defects["resolved_defects"], 1)
	num("closed_defects", defects["closed_defects"], 2)
	num("open_defects", defects["open_defects"], 0)
	num("avg_resolution_days", defects["avg_resolution_days"], 6)

	// ---------------------------------------------------------------------
	// 5. 成本 / 人工投入 / 每成功任务口径
	// ---------------------------------------------------------------------
	w = do("GET", "/api/v1/enterprise/projects/"+h.ProjectID+"/ai-finops?days=30", nil)
	if w.Code != http.StatusOK {
		t.Fatalf("ai-finops: %d %s", w.Code, w.Body.String())
	}
	fin := decode(w)
	str("cost_status", fin["cost_status"], "known")
	num("estimated_cost_usd", fin["estimated_cost_usd"], 4.0)
	num("total_ai_tokens", fin["total_ai_tokens"], 1500)
	num("labor_hours", fin["labor_hours"], 6)
	num("rework_hours", fin["rework_hours"], 2)
	num("effort_input_count", fin["effort_input_count"], 2)
	num("adoption_rate_pct", fin["adoption_rate_pct"], 50)
	num("completed_work_items", fin["completed_work_items"], 5)
	num("cost_per_completed_item_usd", fin["cost_per_completed_item_usd"], 0.8)
	num("benefit_hourly_rate_usd", fin["benefit_hourly_rate_usd"], 50)
	num("labor_cost_usd", fin["labor_cost_usd"], 300)
	num("rework_cost_usd", fin["rework_cost_usd"], 100)
	num("saved_hours", fin["saved_hours"], 3)
	num("net_benefit_usd", fin["net_benefit_usd"], 146)
	num("roi_pct", fin["roi_pct"], 3650)
	num("rework_rate_14d_pct", fin["rework_rate_14d_pct"], 6)

	summary["team_baseline"] = map[string]any{
		"baseline": map[string]any{"prs": 5, "cycle_median_h": 5, "cycle_p90_h": 8, "rework_pct": 4, "clean_pr_pct": 60, "ai_adoption_pct": 40},
		"pilot":    map[string]any{"prs": 5, "cycle_median_h": 6, "cycle_p90_h": 9, "rework_pct": 6, "clean_pr_pct": 60, "ai_adoption_pct": 60},
		"causal_claim_allowed": false,
	}
	summary["cycle_time"] = map[string]any{"count": 2, "avg_hours": 5}
	summary["defects"] = map[string]any{"total": 3, "avg_resolution_days": 6}
	summary["finops"] = map[string]any{
		"cost_status": "known", "estimated_cost_usd": 4.0, "cost_per_completed_item_usd": 0.8,
		"labor_hours": 6, "rework_hours": 2, "labor_cost_usd": 300, "rework_cost_usd": 100,
		"net_benefit_usd": 146, "roi_pct": 3650,
	}

	// ---------------------------------------------------------------------
	// 6. 报告生成（pilot 草稿 → 占位符渲染 → 人工复核 → 发布）
	// ---------------------------------------------------------------------
	opts := execution.DefaultOptions("pilot-acceptance")
	opts.Handlers = map[execution.HandlerKey]execution.JobHandler{}
	execution.RegisterProjectReportDraftHandler(opts.Handlers, h.Server.store, settings)
	worker := execution.Worker{Pool: h.Pool, Store: h.Server.store, Options: opts}

	w = do("POST", "/api/v1/ai/project-reports/drafts", map[string]any{"project_id": h.ProjectID, "report_type": "pilot"})
	if w.Code != http.StatusAccepted {
		t.Fatalf("enqueue pilot report: %d %s", w.Code, w.Body.String())
	}
	taskID := decode(w)["task_id"].(string)
	if n, err := worker.PollOnce(ctx); n != 1 || err != nil {
		t.Fatalf("worker processed %d, err=%v", n, err)
	}
	w = do("GET", "/api/v1/ai/project-reports/drafts/tasks/"+taskID+"?project_id="+h.ProjectID, nil)
	if w.Code != http.StatusOK {
		t.Fatalf("report task: %d %s", w.Code, w.Body.String())
	}
	task := decode(w)
	if task["status"] != "succeeded" || task["draft_id"] == nil {
		t.Fatalf("report task did not succeed: %v", task)
	}
	reportDraftID := task["draft_id"].(string)
	var rawPayload []byte
	if err := h.Pool.QueryRow(ctx, `SELECT payload FROM ai_drafts WHERE id=$1::uuid`, reportDraftID).Scan(&rawPayload); err != nil {
		t.Fatalf("load report draft payload: %v", err)
	}
	payload := map[string]any{}
	if err := json.Unmarshal(rawPayload, &payload); err != nil {
		t.Fatalf("decode report payload: %v", err)
	}
	str("report_type", payload["report_type"], "pilot")
	reportMetrics := payload["metrics"].(map[string]any)
	reportFinOps := reportMetrics["finops"].(map[string]any)
	str("report finops cost_status", reportFinOps["cost_status"], "known")
	num("report cost_per_completed_item_usd", reportFinOps["cost_per_completed_item_usd"], 0.8)
	num("report completed_work_items", reportFinOps["completed_work_items"], 5)
	num("report labor_hours", reportFinOps["labor_hours"], 6)
	num("report rework_hours", reportFinOps["rework_hours"], 2)
	num("report defects total", reportMetrics["defects"].(map[string]any)["total"], 3)
	num("report work_hours actual", reportMetrics["work_hours"].(map[string]any)["actual_hours"], 5.5)
	pilotSegment := reportMetrics["pilot"].(map[string]any)
	pilotGovernance := pilotSegment["metrics"].(map[string]any)
	num("report pilot rework_rate_14d_pct", pilotGovernance["rework_rate_14d_pct"], 6)
	num("report pilot merged_pr_count", pilotGovernance["merged_pr_count"], 5)
	narrative := payload["narrative"].(map[string]any)
	renderedSummary, _ := narrative["rendered"].(map[string]any)["summary"].(string)
	for _, want := range []string{"0.8", "完成事项 5", "缺陷总数 3"} {
		if !strings.Contains(renderedSummary, want) {
			t.Fatalf("rendered report summary %q missing %q", renderedSummary, want)
		}
	}
	placeholders, _ := narrative["placeholders"].(map[string]any)
	if _, ok := placeholders["metrics.finops.cost_per_completed_item_usd"]; !ok {
		t.Fatalf("report narrative did not record the cost placeholder: %v", placeholders)
	}

	review := do("PUT", "/api/v1/ai/project-reports/drafts/"+reportDraftID, map[string]any{
		"expected_revision": 1,
		"summary":           "试点期每成功任务成本 {{metrics.finops.cost_per_completed_item_usd}}",
	})
	if review.Code != http.StatusOK {
		t.Fatalf("review pilot draft: %d %s", review.Code, review.Body.String())
	}
	decision := do("POST", "/api/v1/ai/project-reports/drafts/"+reportDraftID+"/decision", map[string]any{
		"expected_revision": 2, "decision": "accept", "operation_id": "pilot-acceptance-1",
	})
	if decision.Code != http.StatusOK {
		t.Fatalf("publish pilot report: %d %s", decision.Code, decision.Body.String())
	}
	var publishedType string
	var publishedMetrics []byte
	if err := h.Pool.QueryRow(ctx, `SELECT report_type, metrics::text FROM project_reports WHERE draft_id=$1::uuid`, reportDraftID).Scan(&publishedType, &publishedMetrics); err != nil {
		t.Fatalf("published pilot report missing: %v", err)
	}
	if publishedType != "pilot" || !strings.Contains(string(publishedMetrics), `"finops"`) {
		t.Fatalf("published report: type=%q metrics=%s", publishedType, publishedMetrics)
	}
	summary["report"] = map[string]any{
		"report_type": "pilot", "draft_id": reportDraftID, "published": true,
		"rendered_placeholders": len(placeholders),
	}

	// ---------------------------------------------------------------------
	// 7. 未知费用不冒充零（追加一条未实测用量）
	// ---------------------------------------------------------------------
	mustExec("seed unknown usage", `INSERT INTO ai_usage_records
		(id,call_id,project_id,task_type,provider,model,prompt_version,total_tokens,cost_usd,measurement_status,allocation_status,outcome_status) VALUES
		(gen_random_uuid(),'pilot-acc-unknown',$1::uuid,'report.draft','openai','unpriced-model','v1',100,NULL,'unmeasured','allocated','success')`, h.ProjectID)
	w = do("GET", "/api/v1/enterprise/projects/"+h.ProjectID+"/ai-finops?days=30", nil)
	if w.Code != http.StatusOK {
		t.Fatalf("ai-finops unknown: %d %s", w.Code, w.Body.String())
	}
	unknownFin := decode(w)
	str("unknown cost_status", unknownFin["cost_status"], "unknown")
	if unknownFin["cost_per_completed_item_usd"] != nil {
		t.Fatalf("unknown cost must not fabricate per-item cost: %v", unknownFin["cost_per_completed_item_usd"])
	}
	if unknownFin["estimated_cost_usd"] == nil {
		t.Fatalf("measured cost should still be reported: %v", unknownFin)
	}
	summary["unknown_cost"] = map[string]any{
		"cost_status": "unknown", "cost_per_completed_item_usd": nil,
		"estimated_cost_usd": unknownFin["estimated_cost_usd"],
	}

	if mode == "offline" {
		if upstreamHits.Load() < 1 {
			t.Fatalf("offline stub was never called: report generation did not run")
		}
		summary["external_calls"] = 0
		summary["stub_calls"] = upstreamHits.Load()
	} else {
		summary["external_calls"] = "real-provider (1 report draft call, opt-in)"
	}

	reportPath := os.Getenv("PILOT_ACCEPTANCE_REPORT")
	if reportPath == "" {
		reportPath = pilotAcceptanceDefaultReportPath
	}
	encoded, err := json.MarshalIndent(summary, "", "  ")
	if err != nil {
		t.Fatalf("encode acceptance report: %v", err)
	}
	if err := os.WriteFile(reportPath, append(encoded, '\n'), 0o600); err != nil {
		t.Fatalf("write acceptance report %s: %v", reportPath, err)
	}
	t.Logf("pilot acceptance passed (mode=%s, report=%s)", mode, reportPath)
}
