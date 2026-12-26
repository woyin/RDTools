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

// ProjectCRUDDetailError carries an HTTP status and a structured detail payload
// for project CRUD rejections that need more than a plain message.
type ProjectCRUDDetailError struct {
	Status int
	Detail any
}

// Error implements error with a fixed message; callers read Status and Detail.
func (e ProjectCRUDDetailError) Error() string { return "project request rejected" }

var projectCRUDFeatureMetadata = []struct{ ID, Name, Description string }{
	{"requirement.create", "需求创建", "从文本生成事项草稿"}, {"requirement.refine", "需求完善", "生成事项字段完善草稿"}, {"requirement.decompose", "需求拆分", "生成子事项与验收标准草稿"}, {"assistant", "AI 助手", "项目上下文问答与分析"}, {"duplicate.detect", "重复提示", "提示相似事项"}, {"search.semantic", "自然语言搜索", "使用自然语言查找事项"}, {"work_item.triage", "事项分诊", "生成事项分类与分派建议"}, {"test.draft", "测试草稿", "生成测试用例草稿"}, {"project.plan", "项目规划", "生成项目规划草稿"}, {"report.summary", "报表摘要", "生成管理报表摘要"}, {"report.draft", "管理报告草稿", "生成有权威数据和事项引用的站会、周报与回顾草稿"},
}

// projectCRUDAISettings is the decoded shape of projects.ai_settings.
type projectCRUDAISettings struct {
	Enabled map[string]json.RawMessage `json:"enabled_features"`
	Tokens  *int64                     `json:"monthly_token_budget"`
	USD     *string                    `json:"monthly_budget_usd"`
}

// ProjectCRUDSettings reads, and when update is non-nil first replaces, the
// project's AI settings, then returns features, month-to-date budget and usage.
//
// It runs in one transaction that is rolled back on any error. A write needs
// settings:administer plus project edit access; edit access takes the project
// row lock (FOR UPDATE) so concurrent writers serialize. Unregistered feature
// ids are rejected with a 422 before anything is written. The response always
// requires settings:view and project view, so a PUT returns what a GET would.
func (s *Store) ProjectCRUDSettings(ctx context.Context, p authz.Principal, id string, update map[string]any) (map[string]any, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if update != nil {
		if err = projectCRUDSettingsWrite(ctx, tx, p, id, update); err != nil {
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
	settings, err := projectCRUDSettingsDecode(raw)
	if err != nil {
		return nil, err
	}
	features := []map[string]any{}
	for _, f := range projectCRUDFeatureMetadata {
		enabled := string(settings.Enabled[f.ID]) != "false"
		features = append(features, map[string]any{"id": f.ID, "name": f.Name, "description": f.Description, "enabled": enabled})
	}
	now := time.Now().UTC()
	period := time.Date(now.Year(), now.Month(), 1, 0, 0, 0, 0, time.UTC)
	budget, err := projectCRUDSettingsBudget(ctx, tx, id, period, settings)
	if err != nil {
		return nil, err
	}
	usage, err := projectCRUDSettingsUsage(ctx, tx, id, period)
	if err != nil {
		return nil, err
	}
	result := map[string]any{"features": features, "budget": budget, "usage": usage}
	return result, tx.Commit(ctx)
}

// projectCRUDSettingsWrite validates and stores a settings update inside the
// caller's transaction. It requires settings:administer, rejects feature ids
// missing from AIFeatureIDs with a 422, then takes the project row lock via
// projectCRUDAuthorize(edit, lock=true) before the UPDATE.
func projectCRUDSettingsWrite(ctx context.Context, q Querier, p authz.Principal, id string, update map[string]any) error {
	if err := authz.EnsureProjectPermission(ctx, q, p, &id, authz.ResourceSettings, authz.ActionAdminister); err != nil {
		return err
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
		return ProjectCRUDDetailError{Status: 422, Detail: map[string]any{"code": "ai_feature_not_registered", "features": unknown}}
	}
	if _, err := projectCRUDAuthorize(ctx, q, p, id, authz.ActionEdit, true); err != nil {
		return err
	}
	raw, err := json.Marshal(update)
	if err != nil {
		return err
	}
	_, err = q.Exec(ctx, `UPDATE projects SET ai_settings=(($2::jsonb - 'risk_intervention') ||
		CASE WHEN ai_settings::jsonb ? 'risk_intervention'
		THEN jsonb_build_object('risk_intervention',ai_settings->'risk_intervention') ELSE '{}'::jsonb END)::json,
		updated_at=now() WHERE id=$1::uuid`, id, string(raw))
	return err
}

// projectCRUDSettingsDecode parses stored ai_settings JSON.
//
// Historical settings may contain a JSON number rather than a Decimal string.
// Only that property is normalized, so feature switches are never discarded.
func projectCRUDSettingsDecode(raw []byte) (projectCRUDAISettings, error) {
	var settings projectCRUDAISettings
	var object map[string]json.RawMessage
	if err := json.Unmarshal(raw, &object); err != nil {
		return settings, err
	}
	if value := object["monthly_budget_usd"]; len(value) > 0 && string(value) != "null" && value[0] != '"' {
		object["monthly_budget_usd"], _ = json.Marshal(string(value))
		var err error
		raw, err = json.Marshal(object)
		if err != nil {
			return settings, err
		}
	}
	err := json.Unmarshal(raw, &settings)
	return settings, err
}

// projectCRUDSettingsBudget sums month-to-date AI charges (usage records
// without a reservation, settled reservations and live reserved holds) and
// derives the warning level from the larger of the token and USD ratios.
// It is read-only.
func projectCRUDSettingsBudget(ctx context.Context, q Querier, id string, period time.Time, settings projectCRUDAISettings) (map[string]any, error) {
	var tokens int64
	var cost *string
	var unknown bool
	err := q.QueryRow(ctx, `WITH charges AS (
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
	return map[string]any{"period_start": period.Format(time.DateOnly), "monthly_token_budget": settings.Tokens, "monthly_budget_usd": settings.USD, "used_tokens": tokens, "used_cost_usd": cost, "cost_unknown": unknown, "warning_level": warning, "usage_percent": math.Min(100, math.RoundToEven(ratio*1000)/10)}, nil
}

// projectCRUDSettingsUsage returns per-feature month-to-date usage rows, each
// annotated with the adoption rate of the feature's first ledger decisions.
// It is read-only.
func projectCRUDSettingsUsage(ctx context.Context, q Querier, id string, period time.Time) ([]map[string]any, error) {
	usage, err := projectCRUDRows(ctx, q, `SELECT COALESCE(NULLIF(feature_id,''),task_type) AS feature_id,count(*) AS calls,CASE WHEN count(*)=count(cost_usd) THEN sum(cost_usd)::text END AS cost_usd,percentile_disc(0.5) WITHIN GROUP(ORDER BY latency_ms) FILTER(WHERE latency_ms IS NOT NULL) AS latency_p50_ms,percentile_disc(0.95) WITHIN GROUP(ORDER BY latency_ms) FILTER(WHERE latency_ms IS NOT NULL) AS latency_p95_ms FROM ai_usage_records WHERE project_id=$1::uuid AND created_at >= $2::timestamptz GROUP BY COALESCE(NULLIF(feature_id,''),task_type) ORDER BY feature_id`, id, period)
	if err != nil {
		return nil, err
	}
	// Pending and unclassified cohorts do not enter adoption_rate's denominator.
	// Dedupe the first ledger decision before classifying, just like decisions.py.
	rates, err := projectCRUDRows(ctx, q, `WITH first_decision AS(SELECT DISTINCT ON(subject_type,subject_id) * FROM ai_decision_events WHERE project_id=$1::uuid ORDER BY subject_type,subject_id,decided_at,id) SELECT task_type,count(*) FILTER(WHERE decision IN('accepted','modified'))::double precision/NULLIF(count(*) FILTER(WHERE decision IN('accepted','modified','rejected')),0) AS rate FROM first_decision WHERE task_type IS NOT NULL AND generation_batch_id IS NOT NULL AND prompt_version IS NOT NULL GROUP BY task_type`, id)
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
	return usage, nil
}
