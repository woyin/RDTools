package store

import (
	"context"
	"encoding/json"
	"errors"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

const projectTemplateJSON = `to_jsonb(t) - 'updated_at' || jsonb_build_object(
 'workflow_config', NULLIF(t.workflow_config, '')::jsonb,
 'custom_fields_config', NULLIF(t.custom_fields_config, '')::jsonb,
 'board_config', NULLIF(t.board_config, '')::jsonb,
 'issue_types_config', NULLIF(t.issue_types_config, '')::jsonb,
 'created_at', t.created_at)`

// ListProjectTemplates lists templates with system ones first; activeOnly hides
// inactive ones. It is read-only.
func (s *Store) ListProjectTemplates(ctx context.Context, activeOnly bool) ([]json.RawMessage, error) {
	rows, err := s.pool.Query(ctx, `SELECT `+projectTemplateJSON+` FROM project_templates t
 WHERE NOT $1 OR is_active ORDER BY is_system DESC, name`, activeOnly)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := make([]json.RawMessage, 0)
	for rows.Next() {
		var template json.RawMessage
		if err := rows.Scan(&template); err != nil {
			return nil, err
		}
		result = append(result, template)
	}
	return result, rows.Err()
}

func scanProjectTemplate(row pgx.Row) (json.RawMessage, error) {
	var template json.RawMessage
	err := row.Scan(&template)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, ErrNotFound
	}
	return template, err
}

// GetProjectTemplate loads one template as JSON. It is read-only.
func (s *Store) GetProjectTemplate(ctx context.Context, id string) (json.RawMessage, error) {
	return scanProjectTemplate(s.pool.QueryRow(ctx, `SELECT `+projectTemplateJSON+` FROM project_templates t WHERE id=$1`, id))
}

// ProjectTemplateInput is the writable template payload. A nil field means
// "not supplied" and keeps the stored value on update.
type ProjectTemplateInput struct {
	Name         *string        `json:"name"`
	Description  *string        `json:"description"`
	Type         *string        `json:"template_type"`
	Icon         *string        `json:"icon"`
	Workflow     map[string]any `json:"workflow_config"`
	CustomFields map[string]any `json:"custom_fields_config"`
	Board        map[string]any `json:"board_config"`
	IssueTypes   map[string]any `json:"issue_types_config"`
	Active       *bool          `json:"is_active"`
}

func projectTemplateConfig(config map[string]any, create bool) *string {
	if config == nil || (create && len(config) == 0) {
		return nil
	}
	// The API decoder only produces JSON values.
	raw, _ := json.Marshal(config)
	text := string(raw)
	return &text
}

// CreateProjectTemplate inserts a template in a single statement. The
// template type defaults to "simple".
func (s *Store) CreateProjectTemplate(ctx context.Context, data ProjectTemplateInput) (json.RawMessage, error) {
	return scanProjectTemplate(s.pool.QueryRow(ctx, `INSERT INTO project_templates AS t
 (id,name,description,template_type,icon,workflow_config,custom_fields_config,board_config,issue_types_config)
 VALUES (gen_random_uuid(),$1,$2,COALESCE($3,'simple'),$4,$5,$6,$7,$8) RETURNING `+projectTemplateJSON,
		data.Name, data.Description, data.Type, data.Icon, projectTemplateConfig(data.Workflow, true),
		projectTemplateConfig(data.CustomFields, true), projectTemplateConfig(data.Board, true), projectTemplateConfig(data.IssueTypes, true)))
}

// UpdateProjectTemplate patches the supplied fields in a single statement.
// updated_at moves only when at least one field is supplied.
func (s *Store) UpdateProjectTemplate(ctx context.Context, id string, data ProjectTemplateInput) (json.RawMessage, error) {
	return scanProjectTemplate(s.pool.QueryRow(ctx, `UPDATE project_templates AS t SET
 name=COALESCE($2,name), description=COALESCE($3,description), template_type=COALESCE($4,template_type), icon=COALESCE($5,icon),
 workflow_config=COALESCE($6,workflow_config), custom_fields_config=COALESCE($7,custom_fields_config),
 board_config=COALESCE($8,board_config), issue_types_config=COALESCE($9,issue_types_config),
 is_active=COALESCE($10,is_active), updated_at=CASE WHEN
 ROW($2::text,$3::text,$4::text,$5::text,$6::text,$7::text,$8::text,$9::text,$10::boolean) IS DISTINCT FROM
 ROW(NULL::text,NULL::text,NULL::text,NULL::text,NULL::text,NULL::text,NULL::text,NULL::text,NULL::boolean)
 THEN now() ELSE updated_at END WHERE id=$1 RETURNING `+projectTemplateJSON,
		id, data.Name, data.Description, data.Type, data.Icon, projectTemplateConfig(data.Workflow, false),
		projectTemplateConfig(data.CustomFields, false), projectTemplateConfig(data.Board, false), projectTemplateConfig(data.IssueTypes, false), data.Active))
}

// DeleteProjectTemplate removes a non-system template in a single statement
// that locks the row (FOR UPDATE). It returns ErrNotFound for an unknown id and
// a rule error for a system template.
func (s *Store) DeleteProjectTemplate(ctx context.Context, id string) error {
	var system, deleted bool
	err := s.pool.QueryRow(ctx, `WITH target AS MATERIALIZED (SELECT is_system FROM project_templates WHERE id=$1 FOR UPDATE),
 removed AS (DELETE FROM project_templates WHERE id=$1 AND NOT (SELECT is_system FROM target) RETURNING id)
 SELECT is_system, EXISTS(SELECT 1 FROM removed) FROM target`, id).Scan(&system, &deleted)
	if errors.Is(err, pgx.ErrNoRows) {
		return ErrNotFound
	}
	if err != nil {
		return err
	}
	if system {
		return ProjectCRUDDetailError{Status: 403, Detail: "系统模板不可删除"}
	}
	if !deleted {
		return ErrNotFound
	}
	return nil
}

// ErrTemplateUnavailable reports an unknown or inactive project template when
// previewing or creating a project from it.
var ErrTemplateUnavailable = errors.New("project template unavailable")

// projectTemplateSettings is the decoded configuration a project template
// contributes to project creation and preview.
type projectTemplateSettings struct {
	TemplateType       string
	WorkflowStatuses   []map[string]any
	KanbanColumns      []map[string]any
	ProcessMethodology string
	ProcessStages      []map[string]any
	GateConfig         map[string]any
	RolePermissions    []map[string]any
}

func decodeTemplateConfig(raw *string) map[string]any {
	if raw == nil || strings.TrimSpace(*raw) == "" || *raw == "null" {
		return nil
	}
	var out map[string]any
	if json.Unmarshal([]byte(*raw), &out) != nil {
		return nil
	}
	return out
}

func asMapList(value any) []map[string]any {
	entries, ok := value.([]any)
	if !ok {
		return nil
	}
	out := make([]map[string]any, 0, len(entries))
	for _, entry := range entries {
		if item, ok := entry.(map[string]any); ok {
			out = append(out, item)
		}
	}
	return out
}

func loadProjectTemplateConfig(ctx context.Context, q Querier, id string) (projectTemplateSettings, error) {
	var cfg projectTemplateSettings
	var active bool
	var workflow, board, process, gate, role *string
	err := q.QueryRow(ctx, `SELECT template_type, coalesce(is_active, false), workflow_config::text, board_config::text, process_config::text, gate_config::text, role_config::text FROM project_templates WHERE id=$1::uuid`, id).
		Scan(&cfg.TemplateType, &active, &workflow, &board, &process, &gate, &role)
	if errors.Is(err, pgx.ErrNoRows) {
		return projectTemplateSettings{}, ErrTemplateUnavailable
	}
	if err != nil {
		return projectTemplateSettings{}, err
	}
	if !active {
		return projectTemplateSettings{}, ErrTemplateUnavailable
	}
	if decoded := decodeTemplateConfig(workflow); decoded != nil {
		cfg.WorkflowStatuses = asMapList(decoded["statuses"])
	}
	if decoded := decodeTemplateConfig(board); decoded != nil {
		cfg.KanbanColumns = asMapList(decoded["columns"])
	}
	if decoded := decodeTemplateConfig(process); decoded != nil {
		cfg.ProcessMethodology, _ = decoded["methodology"].(string)
		cfg.ProcessStages = asMapList(decoded["stages"])
	}
	cfg.GateConfig = decodeTemplateConfig(gate)
	cfg.RolePermissions = []map[string]any{}
	if decoded := decodeTemplateConfig(role); decoded != nil {
		cfg.RolePermissions = asMapList(decoded["permissions"])
	}
	return cfg, nil
}

func defaultProjectTemplateStatuses() []map[string]any {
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

func defaultProjectTemplateColumns() []map[string]any {
	out := make([]map[string]any, 0, 4)
	for _, column := range DefaultColumns() {
		entry := map[string]any{
			"name": column.Name, "status_key": column.StatusKey,
			"statuses": column.Statuses, "is_done_column": column.IsDoneColumn,
		}
		if column.WIPLimit != nil {
			entry["wip_limit"] = *column.WIPLimit
		} else {
			entry["wip_limit"] = nil
		}
		out = append(out, entry)
	}
	return out
}

// PreviewProjectTemplate resolves what a project template would create without
// writing anything. An unknown or inactive template returns
// ErrTemplateUnavailable.
func (s *Store) PreviewProjectTemplate(ctx context.Context, templateID string) (map[string]any, error) {
	cfg, err := loadProjectTemplateConfig(ctx, s, templateID)
	if err != nil {
		return nil, err
	}
	statuses := cfg.WorkflowStatuses
	if len(statuses) == 0 {
		statuses = defaultProjectTemplateStatuses()
	}
	columns := cfg.KanbanColumns
	if len(columns) == 0 {
		columns = defaultProjectTemplateColumns()
	}
	stages := cfg.ProcessStages
	if stages == nil {
		stages = []map[string]any{}
	}
	gate := cfg.GateConfig
	if gate == nil {
		gate = map[string]any{}
	}
	permissions := cfg.RolePermissions
	if permissions == nil {
		permissions = []map[string]any{}
	}
	methodology := cfg.ProcessMethodology
	if methodology == "" {
		methodology = "scrum"
	}
	return map[string]any{
		"template_id":       templateID,
		"template_type":     cfg.TemplateType,
		"workflow_statuses": statuses,
		"kanban_columns":    columns,
		"process":           map[string]any{"methodology": methodology, "stages": stages},
		"gate_policy":       gate,
		"role_permissions":  permissions,
	}, nil
}

// validateTemplateRolePermissions rejects role overrides that write an owner
// row or grant a permission the creating owner does not hold (for example an
// explicit-only resource such as ai_finops).
func templateString(entry map[string]any, key string) string {
	value, _ := entry[key].(string)
	return value
}

func templateBool(entry map[string]any, key string, fallback bool) bool {
	if value, ok := entry[key].(bool); ok {
		return value
	}
	return fallback
}

func templateInt(entry map[string]any, key string, fallback int) int {
	if value, ok := templateIntValue(entry[key]); ok {
		return value
	}
	return fallback
}

func templateIntValue(value any) (int, bool) {
	switch number := value.(type) {
	case float64:
		if number == float64(int(number)) {
			return int(number), true
		}
	case int:
		return number, true
	}
	return 0, false
}

func templateNullableInt(value any) *int {
	switch number := value.(type) {
	case float64:
		if number == float64(int(number)) {
			converted := int(number)
			return &converted
		}
	case int:
		converted := number
		return &converted
	}
	return nil
}

func templateFloat(entry map[string]any, key string, fallback float64) float64 {
	switch number := entry[key].(type) {
	case float64:
		return number
	case int:
		return float64(number)
	}
	return fallback
}

func templateStringList(value any) []string {
	switch list := value.(type) {
	case []string:
		return list
	case []any:
		out := make([]string, 0, len(list))
		for _, item := range list {
			if text, ok := item.(string); ok {
				out = append(out, text)
			}
		}
		return out
	}
	return []string{}
}

// insertProjectDoDPolicyFromGateConfig writes the project DoD policy a project
// template's gate_config describes inside the caller's transaction.
func insertProjectDoDPolicyFromGateConfig(ctx context.Context, q Querier, projectID string, portfolio any, actorID string, gate map[string]any) error {
	clauses := templateStringList(gate["enabled_clauses"])
	if len(clauses) == 0 {
		clauses = defaultDoDClauseKeys()
	}
	encoded, err := encodeJSONList(clauses)
	if err != nil {
		return err
	}
	var portfolioID *string
	if text, ok := portfolio.(string); ok && text != "" {
		portfolioID = &text
	}
	_, err = q.Exec(ctx, `INSERT INTO project_dod_policies (id, project_id, portfolio_id, enabled_clauses, enforce_on_done, require_spec_gate_on_start, max_pending_reviews_warn, max_pending_reviews_crit, rework_rate_warn_pct, rework_rate_crit_pct, updated_by, created_at, updated_at) VALUES (gen_random_uuid(), $1::uuid, $2::uuid, $3::jsonb, $4, $5, $6, $7, $8, $9, $10::uuid, now(), now())`,
		projectID, nullableUUIDPtr(portfolioID), encoded,
		templateBool(gate, "enforce_on_done", true), templateBool(gate, "require_spec_gate_on_start", false),
		templateInt(gate, "max_pending_reviews_warn", 5), templateInt(gate, "max_pending_reviews_crit", 10),
		templateFloat(gate, "rework_rate_warn_pct", 15.0), templateFloat(gate, "rework_rate_crit_pct", 25.0), nullableUUIDText(actorID))
	return err
}

func validateTemplateRolePermissions(permissions []map[string]any) error {
	for _, entry := range permissions {
		role, _ := entry["role"].(string)
		resource, _ := entry["resource"].(string)
		action, _ := entry["action"].(string)
		allowed, hasAllowed := entry["allowed"].(bool)
		if role != authz.RoleAdmin && role != authz.RoleMember && role != authz.RoleViewer {
			return RuleError{Status: 422, Detail: "模板角色配置无效：role 只能是 admin/member/viewer"}
		}
		if !authz.ValidResource(resource) || !authz.ValidAction(action) || !hasAllowed {
			return RuleError{Status: 422, Detail: "模板角色配置无效：resource/action/allowed 不合法"}
		}
		if allowed && !authz.DefaultAllowed(authz.RoleOwner, resource, action) {
			return RuleError{Status: 422, Detail: "模板角色配置包含调用者无权授予的权限"}
		}
	}
	return nil
}
