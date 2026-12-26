package store

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

// GenericAutomationAction defines one action executed when a generic automation rule matches.
type GenericAutomationAction struct {
	Type   string         `json:"type"`
	Params map[string]any `json:"params"`
}

// GenericAutomationRule defines a Trigger + RQL Condition + Multi-Action rule.
type GenericAutomationRule struct {
	ID           string                    `json:"id"`
	ProjectID    string                    `json:"project_id"`
	Name         string                    `json:"name"`
	TriggerEvent string                    `json:"trigger_event"`
	RQLCondition string                    `json:"rql_condition"`
	Actions      []GenericAutomationAction `json:"actions"`
	IsActive     bool                      `json:"is_active"`
	CreatedBy    *string                   `json:"created_by"`
	CreatedAt    time.Time                 `json:"created_at"`
	UpdatedAt    time.Time                 `json:"updated_at"`
}

// GenericAutomationExecution records one run or dry-run of a generic automation rule.
type GenericAutomationExecution struct {
	ID              string    `json:"id"`
	RuleID          string    `json:"rule_id"`
	ProjectID       string    `json:"project_id"`
	TriggerEvent    string    `json:"trigger_event"`
	MatchedItems    int       `json:"matched_items"`
	ActionsExecuted int       `json:"actions_executed"`
	DryRun          bool      `json:"dry_run"`
	Status          string    `json:"status"`
	Summary         string    `json:"summary"`
	CreatedAt       time.Time `json:"created_at"`
}

// ListGenericAutomationRules returns all generic automation rules for a project.
func (s *Store) ListGenericAutomationRules(ctx context.Context, projectID string) ([]GenericAutomationRule, error) {
	rows, err := s.pool.Query(ctx, `SELECT id::text, project_id::text, name, trigger_event, rql_condition, actions, is_active, created_by::text, created_at, updated_at FROM generic_automation_rules WHERE project_id=$1::uuid ORDER BY created_at DESC`, projectID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := []GenericAutomationRule{}
	for rows.Next() {
		var r GenericAutomationRule
		var raw []byte
		if err := rows.Scan(&r.ID, &r.ProjectID, &r.Name, &r.TriggerEvent, &r.RQLCondition, &raw, &r.IsActive, &r.CreatedBy, &r.CreatedAt, &r.UpdatedAt); err != nil {
			return nil, err
		}
		_ = json.Unmarshal(raw, &r.Actions)
		items = append(items, r)
	}
	return items, rows.Err()
}

// GetGenericAutomationRule fetches a single generic automation rule by ID.
func (s *Store) GetGenericAutomationRule(ctx context.Context, id string) (GenericAutomationRule, error) {
	var r GenericAutomationRule
	var raw []byte
	err := s.pool.QueryRow(ctx, `SELECT id::text, project_id::text, name, trigger_event, rql_condition, actions, is_active, created_by::text, created_at, updated_at FROM generic_automation_rules WHERE id=$1::uuid`, id).
		Scan(&r.ID, &r.ProjectID, &r.Name, &r.TriggerEvent, &r.RQLCondition, &raw, &r.IsActive, &r.CreatedBy, &r.CreatedAt, &r.UpdatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return r, ErrNotFound
	}
	if err != nil {
		return r, err
	}
	_ = json.Unmarshal(raw, &r.Actions)
	return r, nil
}

// CreateGenericAutomationRule inserts a new Trigger + RQL Condition + Multi-Action rule.
func (s *Store) CreateGenericAutomationRule(ctx context.Context, rule GenericAutomationRule, actorID string) (GenericAutomationRule, error) {
	if strings.TrimSpace(rule.Name) == "" || strings.TrimSpace(rule.TriggerEvent) == "" {
		return GenericAutomationRule{}, RuleError{Status: 422, Detail: "规则名称与触发事件必填"}
	}
	if rule.Actions == nil {
		rule.Actions = []GenericAutomationAction{}
	}
	raw, _ := json.Marshal(rule.Actions)
	var id string
	err := s.pool.QueryRow(ctx, `
INSERT INTO generic_automation_rules (id, project_id, name, trigger_event, rql_condition, actions, is_active, created_by)
VALUES (gen_random_uuid(), $1::uuid, $2, $3, $4, $5::jsonb, $6, nullif($7,'')::uuid)
RETURNING id::text
`, rule.ProjectID, rule.Name, rule.TriggerEvent, rule.RQLCondition, raw, rule.IsActive, actorID).Scan(&id)
	if err != nil {
		return GenericAutomationRule{}, err
	}
	return s.GetGenericAutomationRule(ctx, id)
}

// DeleteGenericAutomationRule removes a generic automation rule by ID.
func (s *Store) DeleteGenericAutomationRule(ctx context.Context, id string) error {
	tag, err := s.pool.Exec(ctx, `DELETE FROM generic_automation_rules WHERE id=$1::uuid`, id)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return ErrNotFound
	}
	return nil
}

// RecordGenericAutomationExecution persists an execution or dry-run audit record.
func (s *Store) RecordGenericAutomationExecution(ctx context.Context, ex GenericAutomationExecution) (GenericAutomationExecution, error) {
	err := s.pool.QueryRow(ctx, `
INSERT INTO generic_automation_executions (id, rule_id, project_id, trigger_event, matched_items, actions_executed, dry_run, status, summary)
VALUES (gen_random_uuid(), $1::uuid, $2::uuid, $3, $4, $5, $6, $7, $8)
RETURNING id::text, created_at
`, ex.RuleID, ex.ProjectID, ex.TriggerEvent, ex.MatchedItems, ex.ActionsExecuted, ex.DryRun, ex.Status, ex.Summary).Scan(&ex.ID, &ex.CreatedAt)
	return ex, err
}

// ListGenericAutomationExecutions returns recent executions for a project.
func (s *Store) ListGenericAutomationExecutions(ctx context.Context, projectID string, limit int) ([]GenericAutomationExecution, error) {
	if limit <= 0 || limit > 200 {
		limit = 50
	}
	rows, err := s.pool.Query(ctx, `SELECT id::text, rule_id::text, project_id::text, trigger_event, matched_items, actions_executed, dry_run, status, summary, created_at FROM generic_automation_executions WHERE project_id=$1::uuid ORDER BY created_at DESC LIMIT $2`, projectID, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []GenericAutomationExecution{}
	for rows.Next() {
		var ex GenericAutomationExecution
		if err := rows.Scan(&ex.ID, &ex.RuleID, &ex.ProjectID, &ex.TriggerEvent, &ex.MatchedItems, &ex.ActionsExecuted, &ex.DryRun, &ex.Status, &ex.Summary, &ex.CreatedAt); err != nil {
			return nil, err
		}
		out = append(out, ex)
	}
	return out, rows.Err()
}
