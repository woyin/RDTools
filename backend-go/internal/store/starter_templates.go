package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"reflect"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// StarterTemplate is one active project template with a human-readable summary
// of what applying it to a blank project would create.
type StarterTemplate struct {
	ID          string   `json:"id"`
	Name        string   `json:"name"`
	Description string   `json:"description"`
	Items       []string `json:"items"`
}

// StarterTemplatesResult is the read-only starter-template preview contract.
type StarterTemplatesResult struct {
	Eligible  bool              `json:"eligible"`
	Templates []StarterTemplate `json:"templates"`
}

// StarterTemplateApplyResult reports whether this call wrote the template.
// A repeated request for the same template returns applied=false.
type StarterTemplateApplyResult struct {
	TemplateID string `json:"template_id"`
	Applied    bool   `json:"applied"`
}

func starterTemplateItems(cfg projectTemplateSettings) []string {
	statuses := cfg.WorkflowStatuses
	if len(statuses) == 0 {
		statuses = defaultProjectTemplateStatuses()
	}
	columns := cfg.KanbanColumns
	if len(columns) == 0 {
		columns = defaultProjectTemplateColumns()
	}
	items := []string{
		fmt.Sprintf("工作流状态 %d 个", len(statuses)),
		fmt.Sprintf("看板列 %d 列", len(columns)),
	}
	if len(cfg.ProcessStages) > 0 {
		methodology := cfg.ProcessMethodology
		if methodology == "" {
			methodology = "scrum"
		}
		items = append(items, fmt.Sprintf("研发流程阶段 %d 个（%s）", len(cfg.ProcessStages), methodology))
	}
	if len(cfg.GateConfig) > 0 {
		if templateBool(cfg.GateConfig, "enforce_on_done", true) {
			items = append(items, "完成定义门禁（完成时强制）")
		} else {
			items = append(items, "完成定义门禁（仅记录）")
		}
	}
	if len(cfg.RolePermissions) > 0 {
		items = append(items, fmt.Sprintf("角色权限覆盖 %d 项", len(cfg.RolePermissions)))
	}
	return items
}

// StarterTemplates previews the active templates that can initialize a blank
// project. It is read-only and requires projects.view plus organization scope.
func (s *Store) StarterTemplates(ctx context.Context, p authz.Principal, projectID string) (StarterTemplatesResult, error) {
	if _, err := projectCRUDAuthorize(ctx, s, p, projectID, authz.ActionView, false); err != nil {
		return StarterTemplatesResult{}, err
	}
	rows, err := s.pool.Query(ctx, `SELECT id::text,name,coalesce(description,'') FROM project_templates WHERE is_active ORDER BY is_system DESC,name`)
	if err != nil {
		return StarterTemplatesResult{}, err
	}
	templates := []StarterTemplate{}
	for rows.Next() {
		var id, name, description string
		if err := rows.Scan(&id, &name, &description); err != nil {
			rows.Close()
			return StarterTemplatesResult{}, err
		}
		templates = append(templates, StarterTemplate{ID: id, Name: name, Description: description, Items: []string{}})
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return StarterTemplatesResult{}, err
	}
	rows.Close()
	for i := range templates {
		cfg, err := loadProjectTemplateConfig(ctx, s, templates[i].ID)
		if errors.Is(err, ErrTemplateUnavailable) {
			continue
		}
		if err != nil {
			return StarterTemplatesResult{}, err
		}
		templates[i].Items = starterTemplateItems(cfg)
	}
	var applied bool
	if err := s.pool.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM project_template_applications WHERE project_id=$1::uuid)`, projectID).Scan(&applied); err != nil {
		return StarterTemplatesResult{}, err
	}
	blockers, err := starterTemplateBlockers(ctx, s, projectID)
	if err != nil {
		return StarterTemplatesResult{}, err
	}
	return StarterTemplatesResult{Eligible: !applied && len(blockers) == 0, Templates: templates}, nil
}

// starterTemplateBlockers lists every reason a project is not blank: existing
// business data, existing process/DoD/role/team configuration, or workflow
// statuses and kanban columns that are no longer the creation defaults.
func starterTemplateBlockers(ctx context.Context, q Querier, projectID string) ([]string, error) {
	blockers := []string{}
	tables := []struct{ name, table string }{
		{"work_items", "work_items"},
		{"sprints", "sprints"},
		{"milestones", "milestones"},
		{"releases", "releases"},
		{"test_cases", "test_cases"},
		{"development_processes", "development_processes"},
		{"project_dod_policies", "project_dod_policies"},
		{"role_permissions", "role_permissions"},
		{"project_teams", "project_teams"},
	}
	for _, entry := range tables {
		var exists bool
		if err := q.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM `+entry.table+` WHERE project_id=$1::uuid)`, projectID).Scan(&exists); err != nil {
			return nil, err
		}
		if exists {
			blockers = append(blockers, entry.name)
		}
	}

	expectedStatuses := map[string]string{}
	for _, def := range defaultProjectTemplateStatuses() {
		expectedStatuses[templateString(def, "key")] = fmt.Sprintf("%s|%s|%d", templateString(def, "name"), templateString(def, "category"), templateInt(def, "position", 0))
	}
	rows, err := q.Query(ctx, `SELECT key,name,category,position FROM workflow_statuses WHERE project_id=$1::uuid`, projectID)
	if err != nil {
		return nil, err
	}
	actualStatuses := map[string]string{}
	for rows.Next() {
		var key, name, category string
		var position int
		if err := rows.Scan(&key, &name, &category, &position); err != nil {
			rows.Close()
			return nil, err
		}
		actualStatuses[key] = fmt.Sprintf("%s|%s|%d", name, category, position)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return nil, err
	}
	rows.Close()
	if len(actualStatuses) > 0 && (len(actualStatuses) != len(expectedStatuses) || !reflect.DeepEqual(actualStatuses, expectedStatuses)) {
		blockers = append(blockers, "workflow_statuses")
	}

	var boards int
	if err := q.QueryRow(ctx, `SELECT count(*) FROM kanban_boards WHERE project_id=$1::uuid`, projectID).Scan(&boards); err != nil {
		return nil, err
	}
	if boards > 1 {
		blockers = append(blockers, "kanban_columns")
		return blockers, nil
	}
	if boards == 0 {
		return blockers, nil
	}
	expectedColumns := map[string]string{}
	for _, def := range defaultProjectTemplateColumns() {
		wip := ""
		if limit := templateNullableInt(def["wip_limit"]); limit != nil {
			wip = fmt.Sprintf("%d", *limit)
		}
		expectedColumns[templateString(def, "status_key")] = fmt.Sprintf("%s|%s|%s|%t", templateString(def, "name"), strings.Join(templateStringList(def["statuses"]), ","), wip, templateBool(def, "is_done_column", false))
	}
	columnRows, err := q.Query(ctx, `SELECT name,status_key,statuses::text,coalesce(wip_limit::text,''),is_done_column FROM kanban_columns WHERE board_id IN(SELECT id FROM kanban_boards WHERE project_id=$1::uuid)`, projectID)
	if err != nil {
		return nil, err
	}
	actualColumns := map[string]string{}
	for columnRows.Next() {
		var name, statusKey, statusesText, wip string
		var done bool
		if err := columnRows.Scan(&name, &statusKey, &statusesText, &wip, &done); err != nil {
			columnRows.Close()
			return nil, err
		}
		var statuses []string
		if err := json.Unmarshal([]byte(statusesText), &statuses); err != nil {
			columnRows.Close()
			return nil, err
		}
		actualColumns[statusKey] = fmt.Sprintf("%s|%s|%s|%t", name, strings.Join(statuses, ","), wip, done)
	}
	if err := columnRows.Err(); err != nil {
		columnRows.Close()
		return nil, err
	}
	columnRows.Close()
	if len(actualColumns) > 0 && (len(actualColumns) != len(expectedColumns) || !reflect.DeepEqual(actualColumns, expectedColumns)) {
		blockers = append(blockers, "kanban_columns")
	}
	return blockers, nil
}

func applyStarterRolePermissions(ctx context.Context, q Querier, projectID string, permissions []map[string]any) error {
	for _, entry := range permissions {
		role := templateString(entry, "role")
		resource := templateString(entry, "resource")
		action := templateString(entry, "action")
		allowed := templateBool(entry, "allowed", false)
		if _, err := q.Exec(ctx, `INSERT INTO role_permissions (id, project_id, role, resource, action, allowed, created_at, updated_at) VALUES (gen_random_uuid(), $1::uuid, $2, $3, $4, $5, now(), now()) ON CONFLICT (project_id, role, resource, action) DO NOTHING`, projectID, role, resource, action, allowed); err != nil {
			return err
		}
	}
	return nil
}

// applyStarterTemplateConfig replaces the blank project's default workflow
// configuration with the template's statuses, board columns, process, DoD gate
// and role permission overrides inside the caller's locked transaction.
func applyStarterTemplateConfig(ctx context.Context, tx pgx.Tx, projectID string, portfolio any, actorID string, cfg projectTemplateSettings) error {
	statuses := cfg.WorkflowStatuses
	if len(statuses) == 0 {
		statuses = defaultProjectTemplateStatuses()
	}
	if _, err := tx.Exec(ctx, `DELETE FROM workflow_statuses WHERE project_id=$1::uuid`, projectID); err != nil {
		return err
	}
	if err := projectCreateStatuses(ctx, tx, projectID, statuses); err != nil {
		return err
	}
	columns := cfg.KanbanColumns
	if len(columns) == 0 {
		columns = defaultProjectTemplateColumns()
	}
	var boardID string
	err := tx.QueryRow(ctx, `SELECT id::text FROM kanban_boards WHERE project_id=$1::uuid ORDER BY created_at,id LIMIT 1`, projectID).Scan(&boardID)
	if errors.Is(err, pgx.ErrNoRows) {
		if err = projectCreateBoard(ctx, tx, projectID, columns); err != nil {
			return err
		}
	} else if err != nil {
		return err
	} else {
		if _, err = tx.Exec(ctx, `DELETE FROM kanban_columns WHERE board_id=$1::uuid`, boardID); err != nil {
			return err
		}
		if err = projectInsertKanbanColumns(ctx, tx, boardID, columns); err != nil {
			return err
		}
	}
	if _, _, err = projectCreateProcess(ctx, tx, projectID, &cfg); err != nil {
		return err
	}
	if len(cfg.GateConfig) > 0 {
		if err = insertProjectDoDPolicyFromGateConfig(ctx, tx, projectID, portfolio, actorID, cfg.GateConfig); err != nil {
			return err
		}
	}
	return applyStarterRolePermissions(ctx, tx, projectID, cfg.RolePermissions)
}

// ApplyStarterTemplate initializes one blank project from an active project
// template in a single transaction guarded by a project row lock. Only
// projects.administer may apply; existing members/teams are never touched and
// no real person is invited or granted anything. Repeating the same template
// is idempotent (applied=false), while a different template or a non-blank
// project returns 409.
func (s *Store) ApplyStarterTemplate(ctx context.Context, p authz.Principal, projectID, templateID string) (StarterTemplateApplyResult, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return StarterTemplateApplyResult{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	project, err := projectCRUDAuthorize(ctx, tx, p, projectID, authz.ActionAdminister, true)
	if err != nil {
		return StarterTemplateApplyResult{}, err
	}
	var existing string
	err = tx.QueryRow(ctx, `SELECT template_id::text FROM project_template_applications WHERE project_id=$1::uuid`, projectID).Scan(&existing)
	if err == nil {
		if existing == templateID {
			return StarterTemplateApplyResult{TemplateID: templateID, Applied: false}, tx.Commit(ctx)
		}
		return StarterTemplateApplyResult{}, RuleError{Status: 409, Detail: "项目已应用其他起始模板"}
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return StarterTemplateApplyResult{}, err
	}
	cfg, err := loadProjectTemplateConfig(ctx, tx, templateID)
	if err != nil {
		return StarterTemplateApplyResult{}, err
	}
	if err := validateTemplateRolePermissions(cfg.RolePermissions); err != nil {
		return StarterTemplateApplyResult{}, err
	}
	blockers, err := starterTemplateBlockers(ctx, tx, projectID)
	if err != nil {
		return StarterTemplateApplyResult{}, err
	}
	if len(blockers) > 0 {
		return StarterTemplateApplyResult{}, RuleError{Status: 409, Detail: "项目非空或已自定义配置，无法应用起始模板：" + strings.Join(blockers, ", ")}
	}
	if err = applyStarterTemplateConfig(ctx, tx, projectID, project["portfolio_id"], p.UserID, cfg); err != nil {
		return StarterTemplateApplyResult{}, err
	}
	if _, err = tx.Exec(ctx, `INSERT INTO project_template_applications (project_id, template_id, applied_by, applied_at) VALUES ($1::uuid, $2::uuid, $3::uuid, now())`, projectID, templateID, p.UserID); err != nil {
		var pgErr *pgconn.PgError
		if errors.As(err, &pgErr) && pgErr.Code == "23505" {
			return StarterTemplateApplyResult{}, RuleError{Status: 409, Detail: "项目已应用起始模板"}
		}
		return StarterTemplateApplyResult{}, err
	}
	return StarterTemplateApplyResult{TemplateID: templateID, Applied: true}, tx.Commit(ctx)
}
