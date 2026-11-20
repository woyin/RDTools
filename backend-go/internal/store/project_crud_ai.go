package store

import (
	"context"
	"encoding/json"
	"math"
	"sort"
	"strconv"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

type ProjectCRUDDetailError struct {
	Status int
	Detail any
}

func (e ProjectCRUDDetailError) Error() string { return "project request rejected" }

var projectCRUDFeatureMetadata = []struct{ ID, Name, Description string }{
	{"requirement.create", "需求创建", "从文本生成事项草稿"}, {"requirement.refine", "需求完善", "生成事项字段完善草稿"}, {"requirement.decompose", "需求拆分", "生成子事项与验收标准草稿"}, {"assistant", "AI 助手", "项目上下文问答与分析"}, {"duplicate.detect", "重复提示", "提示相似事项"}, {"search.semantic", "自然语言搜索", "使用自然语言查找事项"}, {"work_item.triage", "事项分诊", "生成事项分类与分派建议"}, {"test.draft", "测试草稿", "生成测试用例草稿"}, {"project.plan", "项目规划", "生成项目规划草稿"}, {"report.summary", "报表摘要", "生成管理报表摘要"}, {"report.draft", "管理报告草稿", "生成有权威数据和事项引用的站会、周报与回顾草稿"},
}

func (s *Store) ProjectCRUDSettings(ctx context.Context, p authz.Principal, id string, update map[string]any) (map[string]any, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if update != nil {
		if err = authz.EnsureProjectPermission(ctx, tx, p, &id, authz.ResourceSettings, authz.ActionAdminister); err != nil {
			return nil, err
		}
		enabled := update["enabled_features"].(map[string]bool)
		known := map[string]bool{}
		for _, feature := range AIFeatureIDs {
			known[feature] = true
		}
		unknown := []string{}
		for feature := range enabled {
			if !known[feature] {
				unknown = append(unknown, feature)
			}
		}
		if len(unknown) > 0 {
			sort.Strings(unknown)
			return nil, ProjectCRUDDetailError{Status: 422, Detail: map[string]any{"code": "ai_feature_not_registered", "features": unknown}}
		}
		if _, err = projectCRUDAuthorize(ctx, tx, p, id, authz.ActionEdit, true); err != nil {
			return nil, err
		}
		raw, err := json.Marshal(update)
		if err != nil {
			return nil, err
		}
		if _, err = tx.Exec(ctx, `UPDATE projects SET ai_settings=$2::json,updated_at=now() WHERE id=$1::uuid`, id, string(raw)); err != nil {
			return nil, err
		}
	}
	// PUT returns the GET response and therefore also requires both read grants.
	if err = authz.EnsureProjectPermission(ctx, tx, p, &id, authz.ResourceSettings, authz.ActionView); err != nil {
		return nil, err
	}
	if _, err = projectCRUDAuthorize(ctx, tx, p, id, authz.ActionView, false); err != nil {
		return nil, err
	}
	var raw []byte
	if err = tx.QueryRow(ctx, `SELECT ai_settings FROM projects WHERE id=$1::uuid`, id).Scan(&raw); err != nil {
		return nil, err
	}
	var settings struct {
		Enabled map[string]json.RawMessage `json:"enabled_features"`
		Tokens  *int64                     `json:"monthly_token_budget"`
		USD     *string                    `json:"monthly_budget_usd"`
	}
	// Historical settings may contain a JSON number rather than a Decimal
	// string. Normalize just that property without discarding feature switches.
	var object map[string]json.RawMessage
	if err = json.Unmarshal(raw, &object); err != nil {
		return nil, err
	}
	if value := object["monthly_budget_usd"]; len(value) > 0 && string(value) != "null" && value[0] != '"' {
		object["monthly_budget_usd"], _ = json.Marshal(string(value))
		raw, err = json.Marshal(object)
		if err != nil {
			return nil, err
		}
	}
	if err = json.Unmarshal(raw, &settings); err != nil {
		return nil, err
	}
	features := []map[string]any{}
	for _, f := range projectCRUDFeatureMetadata {
		enabled := string(settings.Enabled[f.ID]) != "false"
		features = append(features, map[string]any{"id": f.ID, "name": f.Name, "description": f.Description, "enabled": enabled})
	}
	now := time.Now().UTC()
	period := time.Date(now.Year(), now.Month(), 1, 0, 0, 0, 0, time.UTC)
	var tokens int64
	var cost *string
	var unknown bool
	err = tx.QueryRow(ctx, `WITH charges AS (
 SELECT COALESCE(total_tokens,0) AS tokens,cost_usd AS cost FROM ai_usage_records WHERE project_id=$1::uuid AND created_at >= $2::timestamptz AND budget_reservation_id IS NULL
 UNION ALL SELECT COALESCE(settled_tokens,0),settled_cost_usd FROM ai_budget_reservations WHERE project_id=$1::uuid AND period_start=$3::date AND status='settled'
 UNION ALL SELECT reserved_tokens,reserved_cost_usd FROM ai_budget_reservations WHERE project_id=$1::uuid AND period_start=$3::date AND status='reserved' AND expires_at>now())
 SELECT COALESCE(sum(tokens),0)::bigint,CASE WHEN count(*)=count(cost) THEN COALESCE(sum(cost),0)::text END,count(*)<>count(cost) FROM charges`, id, period, period.Format(time.DateOnly)).Scan(&tokens, &cost, &unknown)
	if err != nil {
		return nil, err
	}
	ratio := 0.0
	if settings.Tokens != nil && *settings.Tokens != 0 {
		ratio = float64(tokens) / float64(*settings.Tokens)
	}
	if settings.USD != nil && cost != nil {
		limit, e := strconv.ParseFloat(*settings.USD, 64)
		if e != nil {
			return nil, e
		}
		used, e := strconv.ParseFloat(*cost, 64)
		if e != nil {
			return nil, e
		}
		if limit != 0 && used/limit > ratio {
			ratio = used / limit
		}
	}
	warning := "ok"
	if ratio >= 1 {
		warning = "exceeded"
	} else if ratio >= .8 {
		warning = "warning"
	}
	budget := map[string]any{"period_start": period.Format(time.DateOnly), "monthly_token_budget": settings.Tokens, "monthly_budget_usd": settings.USD, "used_tokens": tokens, "used_cost_usd": cost, "cost_unknown": unknown, "warning_level": warning, "usage_percent": math.Min(100, math.RoundToEven(ratio*1000)/10)}
	usage, err := projectCRUDRows(ctx, tx, `SELECT COALESCE(NULLIF(feature_id,''),task_type) AS feature_id,count(*) AS calls,CASE WHEN count(*)=count(cost_usd) THEN sum(cost_usd)::text END AS cost_usd,percentile_disc(0.5) WITHIN GROUP(ORDER BY latency_ms) FILTER(WHERE latency_ms IS NOT NULL) AS latency_p50_ms,percentile_disc(0.95) WITHIN GROUP(ORDER BY latency_ms) FILTER(WHERE latency_ms IS NOT NULL) AS latency_p95_ms FROM ai_usage_records WHERE project_id=$1::uuid AND created_at >= $2::timestamptz GROUP BY COALESCE(NULLIF(feature_id,''),task_type) ORDER BY feature_id`, id, period)
	if err != nil {
		return nil, err
	}
	// Pending and unclassified cohorts do not enter adoption_rate's denominator.
	// Dedupe the first ledger decision before classifying, just like decisions.py.
	rates, err := projectCRUDRows(ctx, tx, `WITH first_decision AS(SELECT DISTINCT ON(subject_type,subject_id) * FROM ai_decision_events WHERE project_id=$1::uuid ORDER BY subject_type,subject_id,decided_at,id) SELECT task_type,count(*) FILTER(WHERE decision IN('accepted','modified'))::double precision/NULLIF(count(*) FILTER(WHERE decision IN('accepted','modified','rejected')),0) AS rate FROM first_decision WHERE task_type IS NOT NULL AND generation_batch_id IS NOT NULL AND prompt_version IS NOT NULL GROUP BY task_type`, id)
	if err != nil {
		return nil, err
	}
	byFeature := map[string]any{}
	taskFeature := map[string]string{"intake": "requirement.create", "requirement_refinement": "requirement.refine", "work_item_decomposition": "requirement.decompose"}
	for _, rate := range rates {
		if feature, ok := taskFeature[rate["task_type"].(string)]; ok {
			byFeature[feature] = rate["rate"]
		}
	}
	for _, row := range usage {
		row["adoption_rate"] = byFeature[row["feature_id"].(string)]
	}
	result := map[string]any{"features": features, "budget": budget, "usage": usage}
	return result, tx.Commit(ctx)
}
