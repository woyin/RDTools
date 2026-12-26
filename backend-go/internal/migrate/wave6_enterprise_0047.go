package migrate

import (
	"context"
	"encoding/json"

	"github.com/jackc/pgx/v5"
)

// wave6Enterprise0047 is the single shared schema step for E21-E28. It adds
// only structures the wave 2 modules read: project template process/gate/role
// config with system template seeds, enterprise process templates, team norms,
// stage gate roles, AI effort inputs plus the project benefit rate, the
// organization scope on users and projects, one-time OIDC login state, and
// persisted anomaly detection.
func init() { steps["20261224_0047"] = wave6Enterprise0047 }

// System rows are seeded with fixed ids so tests and modules can address them.
const wave6ProjectTemplateIDPrefix = "20261224-0047-4000-8000-00000000000"
const wave6ProcessTemplateIDPrefix = "20261224-0047-4100-8000-00000000000"

func wave6Enterprise0047(ctx context.Context, tx pgx.Tx, up bool) error {
	if up {
		if err := execSQL(ctx, tx, wave6Enterprise0047Up); err != nil {
			return err
		}
		return wave6Enterprise0047Seed(ctx, tx)
	}
	if err := execSQL(ctx, tx, wave6Enterprise0047Lock); err != nil {
		return err
	}
	for _, check := range wave6Enterprise0047Guards {
		if err := refuse(ctx, tx, check[0], check[1]); err != nil {
			return err
		}
	}
	return execSQL(ctx, tx, wave6Enterprise0047Down)
}

var wave6Enterprise0047Up = `
ALTER TABLE project_templates
  ADD COLUMN process_config JSONB,
  ADD COLUMN gate_config JSONB,
  ADD COLUMN role_config JSONB;

CREATE TABLE process_templates (
  id UUID PRIMARY KEY,
  portfolio_id UUID REFERENCES portfolios(id) ON DELETE CASCADE,
  name VARCHAR(200) NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  methodology VARCHAR(30) NOT NULL,
  stages JSONB NOT NULL DEFAULT '[]'::jsonb,
  gate_config JSONB NOT NULL DEFAULT '{}'::jsonb,
  version INTEGER NOT NULL DEFAULT 1,
  is_system BOOLEAN NOT NULL DEFAULT false,
  is_active BOOLEAN NOT NULL DEFAULT true,
  created_by UUID REFERENCES users(id) ON DELETE SET NULL,
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  updated_at TIMESTAMP NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_process_templates_scope_name ON process_templates (coalesce(portfolio_id, '00000000-0000-0000-0000-000000000000'::uuid), name);

CREATE TABLE team_norms (
  id UUID PRIMARY KEY,
  team_id UUID NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
  project_id UUID REFERENCES projects(id) ON DELETE CASCADE,
  norms JSONB NOT NULL DEFAULT '{}'::jsonb,
  version INTEGER NOT NULL DEFAULT 1,
  updated_by UUID REFERENCES users(id) ON DELETE SET NULL,
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  updated_at TIMESTAMP NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_team_norms_scope ON team_norms (team_id, coalesce(project_id, '00000000-0000-0000-0000-000000000000'::uuid));

ALTER TABLE process_stages ADD COLUMN gate_role VARCHAR(30);

CREATE TABLE ai_effort_inputs (
  id UUID PRIMARY KEY,
  project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  work_item_id UUID REFERENCES work_items(id) ON DELETE SET NULL,
  sprint_id UUID REFERENCES sprints(id) ON DELETE SET NULL,
  user_id UUID REFERENCES users(id) ON DELETE SET NULL,
  hours NUMERIC(10,2) NOT NULL CHECK (hours > 0 AND hours <= 1000),
  source VARCHAR(30) NOT NULL DEFAULT 'manual',
  occurred_on DATE NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  created_by UUID REFERENCES users(id) ON DELETE SET NULL,
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  updated_at TIMESTAMP NOT NULL DEFAULT now()
);
CREATE INDEX ix_ai_effort_inputs_project ON ai_effort_inputs (project_id, occurred_on DESC);
CREATE INDEX ix_ai_effort_inputs_work_item ON ai_effort_inputs (work_item_id);
ALTER TABLE projects ADD COLUMN ai_benefit_hourly_rate_usd NUMERIC(12,2)
  CHECK (ai_benefit_hourly_rate_usd IS NULL OR ai_benefit_hourly_rate_usd >= 0);

ALTER TABLE users ADD COLUMN organization_id UUID REFERENCES organizations(id) ON DELETE SET NULL;
ALTER TABLE projects ADD COLUMN organization_id UUID REFERENCES organizations(id) ON DELETE SET NULL;
CREATE INDEX ix_users_organization ON users (organization_id);
CREATE INDEX ix_projects_organization ON projects (organization_id);

CREATE TABLE oauth_login_states (
  id UUID PRIMARY KEY,
  provider VARCHAR(30) NOT NULL,
  state_hash VARCHAR(64) NOT NULL UNIQUE,
  nonce VARCHAR(200) NOT NULL DEFAULT '',
  code_verifier VARCHAR(200) NOT NULL DEFAULT '',
  redirect_uri TEXT NOT NULL DEFAULT '',
  expires_at TIMESTAMPTZ NOT NULL,
  consumed_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_oauth_login_states_expires ON oauth_login_states (expires_at);

CREATE TABLE anomaly_thresholds (
  project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  type VARCHAR(60) NOT NULL,
  threshold JSONB NOT NULL DEFAULT '{}'::jsonb,
  updated_by UUID REFERENCES users(id) ON DELETE SET NULL,
  updated_at TIMESTAMP NOT NULL DEFAULT now(),
  PRIMARY KEY (project_id, type)
);

CREATE TABLE metric_anomalies (
  id UUID PRIMARY KEY,
  project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  type VARCHAR(60) NOT NULL,
  severity VARCHAR(20) NOT NULL DEFAULT 'warning',
  metric_value DOUBLE PRECISION NOT NULL DEFAULT 0,
  expected_range JSONB NOT NULL DEFAULT '{}'::jsonb,
  evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
  ai_status VARCHAR(20) NOT NULL DEFAULT 'unavailable',
  ai_analysis TEXT NOT NULL DEFAULT '',
  dedupe_key VARCHAR(200) NOT NULL,
  detected_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  acknowledged_by UUID REFERENCES users(id) ON DELETE SET NULL,
  acknowledged_at TIMESTAMPTZ,
  dismissed_by UUID REFERENCES users(id) ON DELETE SET NULL,
  dismissed_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_metric_anomalies_dedupe ON metric_anomalies (project_id, dedupe_key);
CREATE INDEX ix_metric_anomalies_detected ON metric_anomalies (project_id, detected_at DESC);
`

// wave6Enterprise0047Lock blocks concurrent writers before the downgrade guards
// run, so no row can appear between a guard and the DDL that drops its table.
var wave6Enterprise0047Lock = `
LOCK TABLE users, projects, process_stages, process_templates, team_norms,
  ai_effort_inputs, oauth_login_states, metric_anomalies, anomaly_thresholds,
  project_templates IN ACCESS EXCLUSIVE MODE
`

var wave6Enterprise0047Guards = [][2]string{
	{"SELECT EXISTS(SELECT 1 FROM users WHERE organization_id IS NOT NULL) OR EXISTS(SELECT 1 FROM projects WHERE organization_id IS NOT NULL)", "cannot drop organization_id while users or projects carry an organization"},
	{"SELECT EXISTS(SELECT 1 FROM ai_effort_inputs)", "cannot drop ai_effort_inputs while effort rows exist"},
	{"SELECT EXISTS(SELECT 1 FROM metric_anomalies)", "cannot drop metric_anomalies while anomaly rows exist"},
	{"SELECT EXISTS(SELECT 1 FROM anomaly_thresholds)", "cannot drop anomaly_thresholds while threshold rows exist"},
	{"SELECT EXISTS(SELECT 1 FROM team_norms)", "cannot drop team_norms while norm rows exist"},
	{"SELECT EXISTS(SELECT 1 FROM process_templates WHERE NOT is_system)", "cannot drop process_templates while custom rows exist"},
	{"SELECT EXISTS(SELECT 1 FROM oauth_login_states WHERE consumed_at IS NULL AND expires_at > now())", "cannot drop oauth_login_states while pending login state exists"},
}

var wave6Enterprise0047Down = `
DROP TABLE IF EXISTS metric_anomalies;
DROP TABLE IF EXISTS anomaly_thresholds;
DROP TABLE IF EXISTS oauth_login_states;
DROP INDEX IF EXISTS ix_projects_organization;
DROP INDEX IF EXISTS ix_users_organization;
ALTER TABLE projects DROP COLUMN IF EXISTS organization_id;
ALTER TABLE projects DROP COLUMN IF EXISTS ai_benefit_hourly_rate_usd;
ALTER TABLE users DROP COLUMN IF EXISTS organization_id;
DROP TABLE IF EXISTS ai_effort_inputs;
ALTER TABLE process_stages DROP COLUMN IF EXISTS gate_role;
DROP TABLE IF EXISTS team_norms;
DROP TABLE IF EXISTS process_templates;
DELETE FROM project_templates WHERE is_system AND id::text LIKE '20261224-0047-4000-8000-00000000000%';
ALTER TABLE project_templates DROP COLUMN IF EXISTS process_config;
ALTER TABLE project_templates DROP COLUMN IF EXISTS gate_config;
ALTER TABLE project_templates DROP COLUMN IF EXISTS role_config;
`

type wave6TemplateSeed struct {
	ID          string
	Name        string
	Description string
	Type        string
	Icon        string
	Methodology string
}

var wave6ProjectTemplateSeeds = []wave6TemplateSeed{
	{wave6ProjectTemplateIDPrefix + "1", "标准瀑布", "阶段评审驱动的瀑布式交付模板", "waterfall", "layers", "waterfall"},
	{wave6ProjectTemplateIDPrefix + "2", "Scrum 迭代", "双周迭代与评审门禁模板", "scrum", "refresh", "scrum"},
	{wave6ProjectTemplateIDPrefix + "3", "看板流动", "WIP 受限的持续流动模板", "kanban", "view_kanban", "kanban"},
	{wave6ProjectTemplateIDPrefix + "4", "混合交付", "阶段规划加迭代执行的混合模板", "hybrid", "shuffle", "hybrid"},
}

var wave6ProcessTemplateSeeds = []wave6TemplateSeed{
	{wave6ProcessTemplateIDPrefix + "1", "标准瀑布流程", "内置瀑布方法论阶段", "waterfall", "", "waterfall"},
	{wave6ProcessTemplateIDPrefix + "2", "Scrum 迭代流程", "内置 Scrum 方法论阶段", "scrum", "", "scrum"},
	{wave6ProcessTemplateIDPrefix + "3", "看板流程", "内置看板方法论阶段", "kanban", "", "kanban"},
	{wave6ProcessTemplateIDPrefix + "4", "混合流程", "内置混合方法论阶段", "hybrid", "", "hybrid"},
}

// wave6StageGateRoles maps each built-in stage name onto the role allowed to
// clear its gate. Owner keeps every gate through the role matrix; these values
// only name the least role that may pass it.
var wave6StageGateRoles = map[string]string{
	"需求分析": "admin", "概要设计": "admin", "编码实现": "member", "系统测试": "admin", "发布上线": "owner",
	"产品待办": "owner", "Sprint 待办": "admin", "开发中": "member", "评审中": "admin", "完成": "admin",
	"待处理": "member", "分析中": "member", "测试中": "admin", "可发布": "admin",
	"阶段需求池": "owner", "方案设计": "admin", "迭代交付": "member", "集成验证": "admin", "发布运营": "owner",
}

func wave6JSON(value any) (string, error) {
	raw, err := json.Marshal(value)
	if err != nil {
		return "", err
	}
	return string(raw), nil
}

func wave6Statuses() []map[string]any {
	return []map[string]any{
		{"key": "needs_triage", "name": "待整理", "category": "todo", "position": 10},
		{"key": "needs_review", "name": "待评审", "category": "todo", "position": 20},
		{"key": "ready_for_planning", "name": "待排期", "category": "todo", "position": 30},
		{"key": "in_progress", "name": "进行中", "category": "in_progress", "position": 40},
		{"key": "needs_validation", "name": "待验证", "category": "in_progress", "position": 50},
		{"key": "done", "name": "已完成", "category": "done", "position": 60},
		{"key": "closed", "name": "已关闭", "category": "done", "position": 70},
	}
}

func wave6BoardColumns() []map[string]any {
	return []map[string]any{
		{"name": "待处理", "status_key": "needs_triage", "statuses": []string{"needs_triage", "needs_review", "ready_for_planning"}, "wip_limit": nil, "is_done_column": false},
		{"name": "进行中", "status_key": "in_progress", "statuses": []string{"in_progress"}, "wip_limit": 5, "is_done_column": false},
		{"name": "待验证", "status_key": "needs_validation", "statuses": []string{"needs_validation"}, "wip_limit": 3, "is_done_column": false},
		{"name": "完成", "status_key": "done", "statuses": []string{"done", "closed"}, "wip_limit": nil, "is_done_column": true},
	}
}

// wave6Stages mirrors the built-in methodology stages in api/processes.go and
// adds the gate_role column the migration introduces.
func wave6Stages(methodology string) []map[string]any {
	type stage struct {
		name, kind, exit string
		wip              int
	}
	table := map[string][]stage{
		"waterfall": {{"需求分析", "analysis", "需求基线评审通过", 0}, {"概要设计", "design", "设计评审通过并完成风险识别", 0}, {"编码实现", "development", "代码评审通过并完成单元测试", 0}, {"系统测试", "testing", "测试报告通过，严重缺陷清零", 0}, {"发布上线", "release", "上线审批、发布说明和回滚方案齐备", 0}},
		"scrum":     {{"产品待办", "backlog", "", 0}, {"Sprint 待办", "analysis", "", 0}, {"开发中", "development", "", 5}, {"评审中", "testing", "", 3}, {"完成", "release", "", 0}},
		"kanban":    {{"待处理", "backlog", "", 0}, {"分析中", "analysis", "", 3}, {"开发中", "development", "", 5}, {"测试中", "testing", "", 4}, {"可发布", "release", "", 0}},
		"hybrid":    {{"阶段需求池", "backlog", "范围和优先级确认", 0}, {"方案设计", "design", "架构与计划评审通过", 0}, {"迭代交付", "development", "", 6}, {"集成验证", "testing", "质量门禁通过", 0}, {"发布运营", "operation", "上线复盘完成", 0}},
	}
	stages := make([]map[string]any, 0, len(table[methodology]))
	for index, item := range table[methodology] {
		entry := map[string]any{
			"name": item.name, "stage_type": item.kind, "sort_order": (index + 1) * 10,
			"gate_role": wave6StageGateRoles[item.name],
		}
		if item.exit != "" {
			entry["exit_criteria"] = item.exit
		}
		if item.wip != 0 {
			entry["wip_limit"] = item.wip
		}
		stages = append(stages, entry)
	}
	return stages
}

func wave6GateConfig(methodology string) map[string]any {
	enforceOnDone := methodology != "kanban"
	return map[string]any{
		"enabled_clauses":            []string{"dod_gate", "spec_gate"},
		"enforce_on_done":            enforceOnDone,
		"require_spec_gate_on_start": methodology == "waterfall" || methodology == "hybrid",
		"max_pending_reviews_warn":   5,
		"max_pending_reviews_crit":   10,
		"rework_rate_warn_pct":       15.0,
		"rework_rate_crit_pct":       25.0,
	}
}

func wave6Enterprise0047Seed(ctx context.Context, tx pgx.Tx) error {
	for _, seed := range wave6ProjectTemplateSeeds {
		workflow, err := wave6JSON(map[string]any{"statuses": wave6Statuses()})
		if err != nil {
			return err
		}
		board, err := wave6JSON(map[string]any{"columns": wave6BoardColumns()})
		if err != nil {
			return err
		}
		process, err := wave6JSON(map[string]any{"methodology": seed.Methodology, "stages": wave6Stages(seed.Methodology)})
		if err != nil {
			return err
		}
		gate, err := wave6JSON(wave6GateConfig(seed.Methodology))
		if err != nil {
			return err
		}
		// System templates ship without role overrides: an empty matrix cannot
		// grant anything beyond authz.DefaultAllowed.
		role, err := wave6JSON(map[string]any{"permissions": []any{}})
		if err != nil {
			return err
		}
		if _, err := tx.Exec(ctx, `INSERT INTO project_templates
 (id,name,description,template_type,icon,workflow_config,custom_fields_config,board_config,issue_types_config,
  process_config,gate_config,role_config,is_system,is_active,created_at,updated_at)
 VALUES ($1::uuid,$2,$3,$4,$5,$6,'{"fields":[]}',$7,'{"types":["task","bug","story"]}',$8::jsonb,$9::jsonb,$10::jsonb,true,true,now(),now())`,
			seed.ID, seed.Name, seed.Description, seed.Type, seed.Icon, workflow, board, process, gate, role); err != nil {
			return err
		}
	}
	for _, seed := range wave6ProcessTemplateSeeds {
		stages, err := wave6JSON(wave6Stages(seed.Methodology))
		if err != nil {
			return err
		}
		gate, err := wave6JSON(wave6GateConfig(seed.Methodology))
		if err != nil {
			return err
		}
		if _, err := tx.Exec(ctx, `INSERT INTO process_templates
 (id,portfolio_id,name,description,methodology,stages,gate_config,version,is_system,is_active,created_at,updated_at)
 VALUES ($1::uuid,NULL,$2,$3,$4,$5::jsonb,$6::jsonb,1,true,true,now(),now())`,
			seed.ID, seed.Name, seed.Description, seed.Methodology, stages, gate); err != nil {
			return err
		}
	}
	return nil
}
