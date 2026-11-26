package store

import (
	"context"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5"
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
