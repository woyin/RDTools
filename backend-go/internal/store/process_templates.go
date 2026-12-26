package store

import (
	"context"
	"encoding/json"
	"errors"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

// ProcessTemplateRecord is the decoded enterprise process template used by
// project creation, process creation from a template, and deletion guards.
type ProcessTemplateRecord struct {
	ID          string
	Name        string
	Description string
	Methodology string
	Stages      []map[string]any
	GateConfig  map[string]any
	Version     int
	IsSystem    bool
	IsActive    bool
}

// ProcessTemplateInput is the writable enterprise process template payload. A
// nil pointer means "not supplied"; on update the stored value is kept.
type ProcessTemplateInput struct {
	PortfolioID  *string
	PortfolioSet bool
	Name         *string
	Description  *string
	Methodology  *string
	Stages       *[]map[string]any
	GateConfig   *map[string]any
	IsActive     *bool
}

func scanProcessTemplate(row pgx.Row) (json.RawMessage, error) {
	var body json.RawMessage
	err := row.Scan(&body)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, ErrNotFound
	}
	return body, err
}

// ListProcessTemplates lists enterprise process templates with system ones
// first. activeOnly hides inactive templates. It is read-only.
func (s *Store) ListProcessTemplates(ctx context.Context, activeOnly bool) ([]json.RawMessage, error) {
	rows, err := s.pool.Query(ctx, `SELECT to_jsonb(t) FROM process_templates t WHERE NOT $1 OR is_active ORDER BY is_system DESC, name, id`, activeOnly)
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

// GetProcessTemplate loads one enterprise process template as JSON. It is
// read-only and returns ErrNotFound for an unknown id.
func (s *Store) GetProcessTemplate(ctx context.Context, id string) (json.RawMessage, error) {
	return scanProcessTemplate(s.pool.QueryRow(ctx, `SELECT to_jsonb(t) FROM process_templates t WHERE id=$1::uuid`, id))
}

// LoadProcessTemplate decodes one template for internal use (project wizard
// and process creation from a template).
func (s *Store) LoadProcessTemplate(ctx context.Context, id string) (ProcessTemplateRecord, error) {
	return loadProcessTemplate(ctx, s, id)
}

func loadProcessTemplate(ctx context.Context, q Querier, id string) (ProcessTemplateRecord, error) {
	var record ProcessTemplateRecord
	var stagesText, gateText string
	err := q.QueryRow(ctx, `SELECT id::text, name, description, methodology, stages::text, gate_config::text, version, is_system, is_active FROM process_templates WHERE id=$1::uuid`, id).
		Scan(&record.ID, &record.Name, &record.Description, &record.Methodology, &stagesText, &gateText, &record.Version, &record.IsSystem, &record.IsActive)
	if errors.Is(err, pgx.ErrNoRows) {
		return ProcessTemplateRecord{}, ErrNotFound
	}
	if err != nil {
		return ProcessTemplateRecord{}, err
	}
	if strings.TrimSpace(stagesText) != "" && stagesText != "null" {
		_ = json.Unmarshal([]byte(stagesText), &record.Stages)
	}
	if strings.TrimSpace(gateText) != "" && gateText != "null" {
		_ = json.Unmarshal([]byte(gateText), &record.GateConfig)
	}
	if record.Stages == nil {
		record.Stages = []map[string]any{}
	}
	if record.GateConfig == nil {
		record.GateConfig = map[string]any{}
	}
	return record, nil
}

func processTemplateStagesJSON(stages []map[string]any) (string, error) {
	if stages == nil {
		stages = []map[string]any{}
	}
	raw, err := json.Marshal(stages)
	if err != nil {
		return "", err
	}
	return string(raw), nil
}

func processTemplateGateJSON(gate map[string]any) (string, error) {
	if gate == nil {
		gate = map[string]any{}
	}
	raw, err := json.Marshal(gate)
	if err != nil {
		return "", err
	}
	return string(raw), nil
}

// CreateProcessTemplate inserts a non-system enterprise process template in a
// single statement. A duplicate (portfolio scope, name) returns a 409 rule
// error through the unique index.
func (s *Store) CreateProcessTemplate(ctx context.Context, data ProcessTemplateInput, actorID string) (json.RawMessage, error) {
	stages, err := processTemplateStagesJSON(derefStages(data.Stages))
	if err != nil {
		return nil, err
	}
	gate, err := processTemplateGateJSON(derefGate(data.GateConfig))
	if err != nil {
		return nil, err
	}
	name := ""
	if data.Name != nil {
		name = *data.Name
	}
	methodology := ""
	if data.Methodology != nil {
		methodology = *data.Methodology
	}
	description := ""
	if data.Description != nil {
		description = *data.Description
	}
	row := s.pool.QueryRow(ctx, `INSERT INTO process_templates (id, portfolio_id, name, description, methodology, stages, gate_config, version, is_system, is_active, created_by, created_at, updated_at) VALUES (gen_random_uuid(), $1::uuid, $2, $3, $4, $5::jsonb, $6::jsonb, 1, false, true, $7::uuid, now(), now()) RETURNING to_jsonb(process_templates)`,
		nullableUUIDPtr(data.PortfolioID), name, description, methodology, stages, gate, nullableUUIDText(actorID))
	body, err := scanProcessTemplate(row)
	if err != nil {
		var pgErr *pgconn.PgError
		if errors.As(err, &pgErr) && pgErr.Code == "23505" {
			return nil, RuleError{Status: 409, Detail: "同名流程模板已存在"}
		}
		return nil, err
	}
	return body, nil
}

// UpdateProcessTemplate patches a non-system template and increments version.
// A system template returns a 409 rule error; an unknown id returns ErrNotFound.
func (s *Store) UpdateProcessTemplate(ctx context.Context, id string, data ProcessTemplateInput) (json.RawMessage, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	var system bool
	err = tx.QueryRow(ctx, `SELECT is_system FROM process_templates WHERE id=$1::uuid FOR UPDATE`, id).Scan(&system)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, ErrNotFound
	}
	if err != nil {
		return nil, err
	}
	if system {
		return nil, RuleError{Status: 409, Detail: "系统流程模板不可修改"}
	}
	var stages, gate *string
	if data.Stages != nil {
		encoded, err := processTemplateStagesJSON(*data.Stages)
		if err != nil {
			return nil, err
		}
		stages = &encoded
	}
	if data.GateConfig != nil {
		encoded, err := processTemplateGateJSON(*data.GateConfig)
		if err != nil {
			return nil, err
		}
		gate = &encoded
	}
	var portfolio any
	if data.PortfolioSet {
		portfolio = nullableUUIDPtr(data.PortfolioID)
	} else {
		portfolio = nil
	}
	body, err := scanProcessTemplate(tx.QueryRow(ctx, `UPDATE process_templates AS t SET name=COALESCE($2,t.name), description=COALESCE($3,t.description), methodology=COALESCE($4,t.methodology), stages=COALESCE($5::jsonb,t.stages), gate_config=COALESCE($6::jsonb,t.gate_config), is_active=COALESCE($7,t.is_active), portfolio_id=CASE WHEN $8::boolean THEN $9::uuid ELSE t.portfolio_id END, version=t.version+1, updated_at=now() WHERE t.id=$1::uuid AND NOT t.is_system RETURNING to_jsonb(t)`,
		id, data.Name, data.Description, data.Methodology, stages, gate, data.IsActive, data.PortfolioSet, portfolio))
	if err != nil {
		var pgErr *pgconn.PgError
		if errors.As(err, &pgErr) && pgErr.Code == "23505" {
			return nil, RuleError{Status: 409, Detail: "同名流程模板已存在"}
		}
		return nil, err
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, err
	}
	return body, nil
}

// DeleteProcessTemplate removes a non-system template that is not referenced by
// a project process. A system template or a referenced template returns a 409
// rule error; an unknown id returns ErrNotFound.
func (s *Store) DeleteProcessTemplate(ctx context.Context, id string) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	var system bool
	err = tx.QueryRow(ctx, `SELECT is_system FROM process_templates WHERE id=$1::uuid FOR UPDATE`, id).Scan(&system)
	if errors.Is(err, pgx.ErrNoRows) {
		return ErrNotFound
	}
	if err != nil {
		return err
	}
	if system {
		return RuleError{Status: 409, Detail: "系统流程模板不可删除"}
	}
	var referenced bool
	if err = tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM development_processes WHERE policy = '{"process_template_id":"' || $1::text || '"}')`, id).Scan(&referenced); err != nil {
		return err
	}
	if referenced {
		return RuleError{Status: 409, Detail: "流程模板已被项目流程引用，无法删除（可改用 is_active=false 停用）"}
	}
	if _, err = tx.Exec(ctx, `DELETE FROM process_templates WHERE id=$1::uuid`, id); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

func derefStages(value *[]map[string]any) []map[string]any {
	if value == nil {
		return nil
	}
	return *value
}

func derefGate(value *map[string]any) map[string]any {
	if value == nil {
		return nil
	}
	return *value
}
