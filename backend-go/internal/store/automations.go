package store

import (
	"context"
	"encoding/json"
	"fmt"

	"github.com/jackc/pgx/v5"
)

var automationTriggers = map[string]bool{"status_changed": true, "test_failed": true, "approval_decided": true, "release_ready": true, "manual": true, "work_item_created": true, "work_item_updated": true, "weekly_schedule": true, "pilot_schedule": true, "sprint_closed": true}
var automationActions = map[string]bool{"create_issue": true, "create_approval": true, "notify_owner": true, "generate_ai_summary": true, "update_status": true, "generate_ai_draft": true}

// ValidAutomationTrigger reports whether the trigger is registered.
func ValidAutomationTrigger(v string) bool { return automationTriggers[v] }

// ValidAutomationAction reports whether the action is registered.
func ValidAutomationAction(v string) bool { return automationActions[v] }

func automationMissing() error { return RuleError{Status: 404, Detail: "自动化规则不存在"} }
func automationRunMissing() error {
	return RuleError{Status: 404, Detail: "自动化运行记录不存在"}
}

// aiAutomationDraftKind maps an AI draft trigger to the draft kind and AI
// feature its action_config.kind must declare.
func aiAutomationDraftKind(trigger string) (kind, feature string, ok bool) {
	switch trigger {
	case "work_item_created", "work_item_updated":
		return "requirement_refinement", "requirement.refine", true
	case "weekly_schedule":
		return "weekly_report", "report.draft", true
	case "pilot_schedule":
		return "pilot_report", "report.draft", true
	case "sprint_closed":
		return "retrospective_report", "report.draft", true
	}
	return "", "", false
}

func validateAutomationConfig(trigger, action, raw string) (string, error) {
	expected, feature, aiTrigger := aiAutomationDraftKind(trigger)
	if action != "generate_ai_draft" {
		if aiTrigger {
			return "", RuleError{Status: 422, Detail: "AI 草稿触发器必须使用 AI 草稿动作"}
		}
		return "", nil
	}
	if !aiTrigger {
		return "", RuleError{Status: 422, Detail: "AI 草稿仅支持事项变更、每周/试点定时触发或迭代关闭触发"}
	}
	if raw == "" {
		raw = "{}"
	}
	var value any
	if err := json.Unmarshal([]byte(raw), &value); err != nil {
		return "", RuleError{Status: 422, Detail: "AI 自动化配置必须是 JSON"}
	}
	config, ok := value.(map[string]any)
	if !ok || len(config) != 1 || config["kind"] == nil {
		return "", RuleError{Status: 422, Detail: "AI 自动化配置只允许指定 kind"}
	}
	if config["kind"] != expected {
		return "", RuleError{Status: 422, Detail: fmt.Sprintf("%s 触发器需要 kind=%s", trigger, expected)}
	}
	return feature, nil
}

// ListAutomationRules returns the rules configured for a project.
func (s *Store) ListAutomationRules(ctx context.Context, project string) ([]json.RawMessage, error) {
	rows, err := s.pool.Query(ctx, `SELECT row_to_json(r) FROM automation_rules r WHERE project_id=$1::uuid ORDER BY created_at DESC,id DESC`, project)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, pgx.RowTo[json.RawMessage])
}

// AutomationRuleProject resolves the project that owns an automation rule.
func (s *Store) AutomationRuleProject(ctx context.Context, id string) (string, error) {
	var project string
	err := s.pool.QueryRow(ctx, `SELECT project_id::text FROM automation_rules WHERE id=$1::uuid`, id).Scan(&project)
	if err == pgx.ErrNoRows {
		return "", automationMissing()
	}
	return project, err
}

// CreateAutomationRule validates and stores a new automation rule.
func (s *Store) CreateAutomationRule(ctx context.Context, project, actor string, data map[string]any) (json.RawMessage, error) {
	raw, _ := data["action_config"].(string)
	feature, err := validateAutomationConfig(data["trigger"].(string), data["action"].(string), raw)
	if err != nil {
		return nil, err
	}
	if feature != "" {
		data["is_active"] = false
	}
	return processRow(s.pool.QueryRow(ctx, `WITH r AS (INSERT INTO automation_rules(id,project_id,created_by_id,name,description,trigger,action,condition,action_config,is_active) SELECT gen_random_uuid(),$1::uuid,$2::uuid,name,description,trigger,action,condition,action_config,coalesce(is_active,true) FROM jsonb_populate_record(NULL::automation_rules,$3::jsonb) RETURNING *) SELECT row_to_json(r) FROM r`, project, actor, data), automationMissing)
}

// UpdateAutomationRule validates rule updates and advances the version used to bind queued jobs.
func (s *Store) UpdateAutomationRule(ctx context.Context, id string, data map[string]any) (json.RawMessage, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	var project, trigger, action string
	var raw *string
	var active bool
	err = tx.QueryRow(ctx, `SELECT project_id::text,trigger,action,action_config,is_active FROM automation_rules WHERE id=$1::uuid FOR UPDATE`, id).Scan(&project, &trigger, &action, &raw, &active)
	if err == pgx.ErrNoRows {
		return nil, automationMissing()
	}
	if err != nil {
		return nil, err
	}
	if v, ok := data["trigger"].(string); ok {
		trigger = v
	}
	if v, ok := data["action"].(string); ok {
		action = v
	}
	if v, ok := data["action_config"]; ok {
		raw = nil
		if text, ok := v.(string); ok {
			raw = &text
		}
	}
	if v, ok := data["is_active"].(bool); ok {
		active = v
	}
	config := ""
	if raw != nil {
		config = *raw
	}
	feature, err := validateAutomationConfig(trigger, action, config)
	if err != nil {
		return nil, err
	}
	if feature != "" && active {
		var settings []byte
		if err = tx.QueryRow(ctx, `SELECT ai_settings FROM projects WHERE id=$1::uuid`, project).Scan(&settings); err != nil {
			return nil, err
		}
		if !decodeAISettings(settings).featureEnabled(feature) {
			return nil, RuleError{Status: 403, Detail: "项目已关闭此 AI 功能"}
		}
	}
	result, err := processRow(tx.QueryRow(ctx, `WITH u AS (UPDATE automation_rules r SET (name,description,trigger,action,condition,action_config,is_active,version,updated_at)=(SELECT v.name,v.description,v.trigger,v.action,v.condition,v.action_config,v.is_active,r.version+1,now() FROM jsonb_populate_record(r,$2::jsonb) v) WHERE r.id=$1::uuid RETURNING *) SELECT row_to_json(u) FROM u`, id, data), automationMissing)
	if err != nil {
		return nil, err
	}
	return result, tx.Commit(ctx)
}

// DeleteAutomationRule removes the rule from its project.
func (s *Store) DeleteAutomationRule(ctx context.Context, id string) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	var rule string
	if err = tx.QueryRow(ctx, `SELECT id::text FROM automation_rules WHERE id=$1::uuid FOR UPDATE`, id).Scan(&rule); err != nil {
		if err == pgx.ErrNoRows {
			return automationMissing()
		}
		return err
	}
	if _, err = tx.Exec(ctx, `DELETE FROM automation_runs WHERE rule_id=$1::uuid`, id); err != nil {
		return err
	}
	if _, err = tx.Exec(ctx, `DELETE FROM automation_rules WHERE id=$1::uuid`, id); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

const automationRunJSON = `(to_jsonb(r)-'job_id'-'idempotency_key')||jsonb_build_object('token_usage',NULL,'cost_usd',NULL,'usage_unknown',false)`

// ListAutomationRuns returns recent execution records for the rule.
func (s *Store) ListAutomationRuns(ctx context.Context, rule, project string) ([]json.RawMessage, error) {
	rows, err := s.pool.Query(ctx, `SELECT `+automationRunJSON+`||jsonb_build_object('token_usage',u.tokens,'cost_usd',u.cost,'usage_unknown',u.unknown)
 FROM automation_runs r CROSS JOIN LATERAL (SELECT CASE WHEN count(total_tokens)=count(*) THEN sum(total_tokens) END AS tokens,
 CASE WHEN count(cost_usd)=count(*) THEN sum(cost_usd)::text END AS cost,
 count(total_tokens)<>count(*) OR count(cost_usd)<>count(*) AS unknown FROM ai_usage_records WHERE project_id=$2::uuid AND job_id=r.job_id) u
 WHERE rule_id=$1::uuid ORDER BY r.created_at DESC,r.id DESC`, rule, project)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, pgx.RowTo[json.RawMessage])
}

// SimulateAutomationRule evaluates the rule using the supplied simulation inputs.
func (s *Store) SimulateAutomationRule(ctx context.Context, rule string) (json.RawMessage, error) {
	var trigger, action string
	err := s.pool.QueryRow(ctx, `SELECT trigger,action FROM automation_rules WHERE id=$1::uuid`, rule).Scan(&trigger, &action)
	if err == pgx.ErrNoRows {
		return nil, automationMissing()
	}
	if err != nil {
		return nil, err
	}
	if action == "generate_ai_draft" {
		return nil, RuleError{Status: 422, Detail: "AI 草稿规则通过真实事项事件、每周/试点定时队列或迭代关闭事件运行；此接口只提供动作预览"}
	}
	return insertAutomationRun(ctx, s.pool, rule, "skipped", nil, fmt.Sprintf("模拟预览：当 %s 时执行 %s；未执行动作，也未修改数据。", trigger, action))
}
