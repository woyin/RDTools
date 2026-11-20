package store

import (
	"context"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5"
)

const securityLevelColumns = `id, project_id, name, description, allowed_roles, created_at`

func (s *Store) ListSecurityLevels(ctx context.Context, project string) ([]json.RawMessage, error) {
	rows, err := s.pool.Query(ctx, `SELECT row_to_json(level) FROM (SELECT `+securityLevelColumns+` FROM security_levels WHERE project_id=$1::uuid ORDER BY name) level`, project)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, pgx.RowTo[json.RawMessage])
}

func (s *Store) SecurityLevelProject(ctx context.Context, id string) (string, error) {
	var project string
	err := s.pool.QueryRow(ctx, `SELECT project_id::text FROM security_levels WHERE id=$1::uuid`, id).Scan(&project)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", securityLevelNotFound()
	}
	return project, err
}

func securityLevelNotFound() error { return RuleError{Status: 404, Detail: "安全级别不存在"} }

func scanSecurityLevel(row pgx.Row) (json.RawMessage, error) {
	var level json.RawMessage
	err := row.Scan(&level)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, securityLevelNotFound()
	}
	return level, err
}

func (s *Store) CreateSecurityLevel(ctx context.Context, project, name string, description *string, roles string) (json.RawMessage, error) {
	return scanSecurityLevel(s.pool.QueryRow(ctx, `WITH level AS (INSERT INTO security_levels (id,project_id,name,description,allowed_roles) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4) RETURNING `+securityLevelColumns+`) SELECT row_to_json(level) FROM level`, project, name, description, roles))
}

func (s *Store) UpdateSecurityLevel(ctx context.Context, id string, name, description, roles *string) (json.RawMessage, error) {
	return scanSecurityLevel(s.pool.QueryRow(ctx, `WITH level AS (UPDATE security_levels SET name=coalesce($2,name),description=coalesce($3,description),allowed_roles=coalesce($4,allowed_roles),updated_at=CASE WHEN (name,description,allowed_roles) IS DISTINCT FROM (coalesce($2,name),coalesce($3,description),coalesce($4,allowed_roles)) THEN now() ELSE updated_at END WHERE id=$1::uuid RETURNING `+securityLevelColumns+`) SELECT row_to_json(level) FROM level`, id, name, description, roles))
}

func (s *Store) DeleteSecurityLevel(ctx context.Context, id string) error {
	// The link's foreign key cascades this delete in the same statement.
	tag, err := s.pool.Exec(ctx, `DELETE FROM security_levels WHERE id=$1::uuid`, id)
	if err == nil && tag.RowsAffected() == 0 {
		return securityLevelNotFound()
	}
	return err
}

func (s *Store) WorkItemSecurityLevel(ctx context.Context, id string) (json.RawMessage, error) {
	return scanSecurityLevel(s.pool.QueryRow(ctx, `SELECT (SELECT row_to_json(level) FROM (SELECT `+securityLevelColumns+` FROM security_levels WHERE id=(SELECT security_level_id FROM work_item_security_levels WHERE work_item_id=$1::uuid)) level)`, id))
}

func (s *Store) SetWorkItemSecurityLevel(ctx context.Context, item string, level *string) (json.RawMessage, error) {
	if level == nil {
		_, err := s.pool.Exec(ctx, `DELETE FROM work_item_security_levels WHERE work_item_id=$1::uuid`, item)
		return nil, err
	}
	return scanSecurityLevel(s.pool.QueryRow(ctx, `WITH level AS (SELECT `+securityLevelColumns+` FROM security_levels WHERE id=$2::uuid FOR KEY SHARE), linked AS (
 INSERT INTO work_item_security_levels (id,work_item_id,security_level_id) SELECT gen_random_uuid(),$1::uuid,id FROM level
 ON CONFLICT (work_item_id) DO UPDATE SET id=EXCLUDED.id,security_level_id=EXCLUDED.security_level_id,created_at=EXCLUDED.created_at,updated_at=EXCLUDED.updated_at
 RETURNING security_level_id) SELECT row_to_json(level) FROM level JOIN linked ON linked.security_level_id=level.id`, item, *level))
}
