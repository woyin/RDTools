package store

import (
	"context"
	"encoding/json"
	"errors"
	"math"
	"sort"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

// CapacityBreakdownItem represents one executor's daily coding, review, and verification capacity.
type CapacityBreakdownItem struct {
	CapacityID              string  `json:"capacity_id"`
	UserID                  string  `json:"user_id"`
	CodingHoursPerDay       float64 `json:"coding_hours_per_day"`
	ReviewHoursPerDay       float64 `json:"review_hours_per_day"`
	VerificationHoursPerDay float64 `json:"verification_hours_per_day"`
	MaxReviewSlots          int     `json:"max_review_slots"`
}

// ProjectCapacitySummary aggregates coding vs review/verification capacity against pending PR backlog.
type ProjectCapacitySummary struct {
	ProjectID                    string                  `json:"project_id"`
	TotalCodingHoursPerDay       float64                 `json:"total_coding_hours_per_day"`
	TotalReviewHoursPerDay       float64                 `json:"total_review_hours_per_day"`
	TotalVerificationHoursPerDay float64                 `json:"total_verification_hours_per_day"`
	PendingReviewBacklog         int                     `json:"pending_review_backlog"`
	ReviewOverloaded             bool                    `json:"review_overloaded"`
	Members                      []CapacityBreakdownItem `json:"members"`
}

// GetProjectCapacitySummary computes the explicit review/verification capacity breakdown for a project.
func (s *Store) GetProjectCapacitySummary(ctx context.Context, projectID string) (ProjectCapacitySummary, error) {
	out := ProjectCapacitySummary{ProjectID: projectID, Members: []CapacityBreakdownItem{}}
	rows, err := s.pool.Query(ctx, `SELECT id::text, user_id::text, coalesce(available_hours_per_day,0), coalesce(review_hours_per_day,0), coalesce(verification_hours_per_day,0), coalesce(max_review_slots,0) FROM executor_capacities WHERE project_id=$1::uuid ORDER BY created_at ASC`, projectID)
	if err != nil {
		return out, err
	}
	defer rows.Close()
	totalSlots := 0
	for rows.Next() {
		var item CapacityBreakdownItem
		var totalHours float64
		if err := rows.Scan(&item.CapacityID, &item.UserID, &totalHours, &item.ReviewHoursPerDay, &item.VerificationHoursPerDay, &item.MaxReviewSlots); err != nil {
			return out, err
		}
		coding := totalHours - item.ReviewHoursPerDay - item.VerificationHoursPerDay
		if coding < 0 {
			coding = 0
		}
		item.CodingHoursPerDay = math.Round(coding*100) / 100
		out.TotalCodingHoursPerDay += item.CodingHoursPerDay
		out.TotalReviewHoursPerDay += item.ReviewHoursPerDay
		out.TotalVerificationHoursPerDay += item.VerificationHoursPerDay
		totalSlots += item.MaxReviewSlots
		out.Members = append(out.Members, item)
	}
	if err := rows.Err(); err != nil {
		return out, err
	}
	_ = s.pool.QueryRow(ctx, `SELECT count(*) FROM pr_review_metrics WHERE project_id=$1::uuid AND state='open'`, projectID).Scan(&out.PendingReviewBacklog)
	if totalSlots > 0 && out.PendingReviewBacklog > totalSlots {
		out.ReviewOverloaded = true
	} else if totalSlots == 0 && out.PendingReviewBacklog > 0 && out.TotalReviewHoursPerDay <= 0 {
		out.ReviewOverloaded = true
	}
	return out, nil
}

// UpdateCapacityReviewHours sets the explicit daily review and verification hours for an executor capacity row.
func (s *Store) UpdateCapacityReviewHours(ctx context.Context, capacityID string, reviewHours, verificationHours float64) error {
	if reviewHours < 0 || verificationHours < 0 {
		return RuleError{Status: 422, Detail: "评审与验证工时不能为负数"}
	}
	tag, err := s.pool.Exec(ctx, `UPDATE executor_capacities SET review_hours_per_day=$2, verification_hours_per_day=$3, updated_at=now() WHERE id=$1::uuid`, capacityID, reviewHours, verificationHours)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return ErrNotFound
	}
	return nil
}

// KanbanColumnWIPStatus describes a board column's WIP limit and active item count.
type KanbanColumnWIPStatus struct {
	ColumnID       string `json:"column_id"`
	Name           string `json:"name"`
	StatusKey      string `json:"status_key"`
	WIPLimit       *int   `json:"wip_limit"`
	EnforceWIPHard bool   `json:"enforce_wip_hard"`
	ActiveCount    int    `json:"active_count"`
	OverLimit      bool   `json:"over_limit"`
}

// KanbanSLEMetrics summarizes Service Level Expectation and downstream WIP protection for a board.
type KanbanSLEMetrics struct {
	BoardID                string                  `json:"board_id"`
	BoardName              string                  `json:"board_name"`
	SLEDays                *int                    `json:"sle_days"`
	SLEPercentile          int                     `json:"sle_percentile"`
	SampleCount            int                     `json:"sample_count"`
	ActualPercentileDays   float64                 `json:"actual_percentile_days"`
	SLECompliant           bool                    `json:"sle_compliant"`
	DownstreamWIPProtected bool                    `json:"downstream_wip_protected"`
	Columns                []KanbanColumnWIPStatus `json:"columns"`
}

// UpdateKanbanBoardSLE configures the Service Level Expectation target on a kanban board.
func (s *Store) UpdateKanbanBoardSLE(ctx context.Context, boardID string, sleDays *int, slePercentile int) error {
	if slePercentile <= 0 || slePercentile > 100 {
		slePercentile = 85
	}
	tag, err := s.pool.Exec(ctx, `UPDATE kanban_boards SET sle_days=$2, sle_percentile=$3 WHERE id=$1::uuid`, boardID, sleDays, slePercentile)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return ErrNotFound
	}
	return nil
}

// KanbanGovernanceProject resolves access scope from a board or one of its columns.
func (s *Store) KanbanGovernanceProject(ctx context.Context, id string, column bool) (*string, error) {
	query := `SELECT project_id::text FROM kanban_boards WHERE id=$1::uuid`
	if column {
		query = `SELECT b.project_id::text FROM kanban_boards b JOIN kanban_columns c ON c.board_id=b.id WHERE c.id=$1::uuid`
	}
	var projectID *string
	err := s.pool.QueryRow(ctx, query, id).Scan(&projectID)
	if errors.Is(err, pgx.ErrNoRows) {
		if column {
			return nil, ErrColumnNotFound
		}
		return nil, ErrBoardNotFound
	}
	return projectID, err
}

// UpdateKanbanColumnWIPHard saves the capacity and enforcement flag together.
func (s *Store) UpdateKanbanColumnWIPHard(ctx context.Context, columnID string, wipLimit *int, enforceHard bool) error {
	tag, err := s.pool.Exec(ctx, `UPDATE kanban_columns SET wip_limit=$2, enforce_wip_hard=$3 WHERE id=$1::uuid`, columnID, wipLimit, enforceHard)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return ErrNotFound
	}
	return nil
}

// GetKanbanSLEMetrics evaluates SLE percentile compliance and downstream review/verify WIP protection.
func (s *Store) GetKanbanSLEMetrics(ctx context.Context, boardID string) (KanbanSLEMetrics, error) {
	out := KanbanSLEMetrics{BoardID: boardID, SLEPercentile: 85, SLECompliant: true, Columns: []KanbanColumnWIPStatus{}}
	var projectID *string
	err := s.pool.QueryRow(ctx, `SELECT name, project_id::text, sle_days, coalesce(sle_percentile,85) FROM kanban_boards WHERE id=$1::uuid`, boardID).
		Scan(&out.BoardName, &projectID, &out.SLEDays, &out.SLEPercentile)
	if errors.Is(err, pgx.ErrNoRows) {
		return out, ErrNotFound
	}
	if err != nil {
		return out, err
	}
	if err := s.fillKanbanWIPColumns(ctx, boardID, projectID, &out); err != nil {
		return out, err
	}
	if projectID != nil {
		s.fillKanbanSLECycleTime(ctx, *projectID, &out)
	}
	return out, nil
}

func (s *Store) fillKanbanWIPColumns(ctx context.Context, boardID string, projectID *string, out *KanbanSLEMetrics) error {
	rows, err := s.pool.Query(ctx, `SELECT c.id::text, c.name, c.status_key, c.wip_limit, coalesce(c.enforce_wip_hard,false), coalesce(sum(w.active), 0)::bigint
 FROM kanban_columns c
 LEFT JOIN (SELECT status, count(*) AS active FROM work_items WHERE project_id=$2::uuid GROUP BY status) w
 ON (`+columnKeysSQL+`) ? w.status
 WHERE c.board_id=$1::uuid GROUP BY c.id,c.name,c.status_key,c.wip_limit,c.enforce_wip_hard,c.sort_order ORDER BY c.sort_order`, boardID, projectID)
	if err != nil {
		return err
	}
	defer rows.Close()
	for rows.Next() {
		var col KanbanColumnWIPStatus
		if err := rows.Scan(&col.ColumnID, &col.Name, &col.StatusKey, &col.WIPLimit, &col.EnforceWIPHard, &col.ActiveCount); err != nil {
			return err
		}
		if col.WIPLimit != nil && col.ActiveCount > *col.WIPLimit {
			col.OverLimit = true
		}
		lower := strings.ToLower(col.Name + " " + col.StatusKey)
		if (strings.Contains(lower, "review") || strings.Contains(lower, "verify") || strings.Contains(lower, "test") || strings.Contains(lower, "评审") || strings.Contains(lower, "验证")) && col.WIPLimit != nil && *col.WIPLimit > 0 {
			out.DownstreamWIPProtected = true
		}
		out.Columns = append(out.Columns, col)
	}
	return rows.Err()
}

func (s *Store) fillKanbanSLECycleTime(ctx context.Context, projectID string, out *KanbanSLEMetrics) {
	rows, err := s.pool.Query(ctx, `SELECT EXTRACT(EPOCH FROM (updated_at - created_at))/86400.0 FROM work_items WHERE project_id=$1::uuid AND status IN ('done','closed','completed') AND updated_at >= created_at`, projectID)
	if err != nil {
		return
	}
	defer rows.Close()
	var days []float64
	for rows.Next() {
		var d float64
		if err := rows.Scan(&d); err == nil {
			days = append(days, d)
		}
	}
	out.SampleCount = len(days)
	if len(days) == 0 {
		return
	}
	sort.Float64s(days)
	idx := int(math.Ceil(float64(out.SLEPercentile)/100.0*float64(len(days)))) - 1
	if idx < 0 {
		idx = 0
	}
	if idx >= len(days) {
		idx = len(days) - 1
	}
	out.ActualPercentileDays = math.Round(days[idx]*100) / 100
	if out.SLEDays != nil {
		out.SLECompliant = out.ActualPercentileDays <= float64(*out.SLEDays)
	}
}

// ApprovedAITool describes one approved or restricted AI tool in a portfolio policy.
type ApprovedAITool struct {
	Name     string `json:"name"`
	Provider string `json:"provider"`
	Scope    string `json:"scope"`
	Approved bool   `json:"approved"`
}

// PortfolioAIPolicy stores portfolio-wide AI tool whitelist, data boundary rules, and shared DoD defaults.
type PortfolioAIPolicy struct {
	ID                     string           `json:"id"`
	PortfolioID            string           `json:"portfolio_id"`
	ApprovedTools          []ApprovedAITool `json:"approved_tools"`
	DataBoundaryRules      string           `json:"data_boundary_rules"`
	LicenseComplianceOwner string           `json:"license_compliance_owner"`
	DefaultDoDClauses      []string         `json:"default_dod_clauses"`
	ReviewCadenceDays      int              `json:"review_cadence_days"`
	Version                int              `json:"version"`
	UpdatedBy              *string          `json:"updated_by"`
	UpdatedAt              time.Time        `json:"updated_at"`
}

// GetPortfolioAIPolicy loads or synthesizes the default AI governance policy for a portfolio.
func (s *Store) GetPortfolioAIPolicy(ctx context.Context, portfolioID string) (PortfolioAIPolicy, error) {
	var exists bool
	if err := s.pool.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM portfolios WHERE id=$1::uuid)`, portfolioID).Scan(&exists); err != nil {
		return PortfolioAIPolicy{}, err
	}
	if !exists {
		return PortfolioAIPolicy{}, ErrNotFound
	}
	out := PortfolioAIPolicy{
		PortfolioID:       portfolioID,
		ApprovedTools:     []ApprovedAITool{},
		DefaultDoDClauses: []string{"independent_code_review", "independent_seen_red_test", "contract_verified"},
		ReviewCadenceDays: 30,
		Version:           1,
	}
	var toolsRaw, clausesRaw []byte
	err := s.pool.QueryRow(ctx, `SELECT id::text, approved_tools, data_boundary_rules, license_compliance_owner, default_dod_clauses, review_cadence_days, version, updated_by::text, updated_at FROM portfolio_ai_policies WHERE portfolio_id=$1::uuid`, portfolioID).
		Scan(&out.ID, &toolsRaw, &out.DataBoundaryRules, &out.LicenseComplianceOwner, &clausesRaw, &out.ReviewCadenceDays, &out.Version, &out.UpdatedBy, &out.UpdatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return out, nil
	}
	if err != nil {
		return out, err
	}
	_ = json.Unmarshal(toolsRaw, &out.ApprovedTools)
	_ = json.Unmarshal(clausesRaw, &out.DefaultDoDClauses)
	return out, nil
}

// UpsertPortfolioAIPolicy creates or updates a portfolio's AI governance policy and increments its version.
func (s *Store) UpsertPortfolioAIPolicy(ctx context.Context, policy PortfolioAIPolicy, actorID string) (PortfolioAIPolicy, error) {
	if policy.ApprovedTools == nil {
		policy.ApprovedTools = []ApprovedAITool{}
	}
	if policy.DefaultDoDClauses == nil {
		policy.DefaultDoDClauses = []string{}
	}
	if policy.ReviewCadenceDays <= 0 {
		policy.ReviewCadenceDays = 30
	}
	toolsJSON, _ := json.Marshal(policy.ApprovedTools)
	clausesJSON, _ := json.Marshal(policy.DefaultDoDClauses)
	_, err := s.pool.Exec(ctx, `
INSERT INTO portfolio_ai_policies (id, portfolio_id, approved_tools, data_boundary_rules, license_compliance_owner, default_dod_clauses, review_cadence_days, version, updated_by)
VALUES (gen_random_uuid(), $1::uuid, $2::jsonb, $3, $4, $5::jsonb, $6, 1, nullif($7,'')::uuid)
ON CONFLICT (portfolio_id) DO UPDATE SET
  approved_tools = EXCLUDED.approved_tools,
  data_boundary_rules = EXCLUDED.data_boundary_rules,
  license_compliance_owner = EXCLUDED.license_compliance_owner,
  default_dod_clauses = EXCLUDED.default_dod_clauses,
  review_cadence_days = EXCLUDED.review_cadence_days,
  version = portfolio_ai_policies.version + 1,
  updated_by = EXCLUDED.updated_by,
  updated_at = now()
`, policy.PortfolioID, toolsJSON, policy.DataBoundaryRules, policy.LicenseComplianceOwner, clausesJSON, policy.ReviewCadenceDays, actorID)
	if err != nil {
		return PortfolioAIPolicy{}, err
	}
	return s.GetPortfolioAIPolicy(ctx, policy.PortfolioID)
}

// IMCallbackEvent records an idempotent interactive card callback from an IM platform.
type IMCallbackEvent struct {
	ID              string         `json:"id"`
	IntegrationID   *string        `json:"integration_id"`
	Platform        string         `json:"platform"`
	IdempotencyKey  string         `json:"idempotency_key"`
	ActionType      string         `json:"action_type"`
	EntityType      string         `json:"entity_type"`
	EntityID        string         `json:"entity_id"`
	ActorExternalID string         `json:"actor_external_id"`
	Payload         map[string]any `json:"payload"`
	Status          string         `json:"status"`
	ResultMessage   string         `json:"result_message"`
	CreatedAt       time.Time      `json:"created_at"`
}

// RecordIMCallbackEvent inserts an IM callback event idempotently by idempotency_key.
func (s *Store) RecordIMCallbackEvent(ctx context.Context, ev IMCallbackEvent) (IMCallbackEvent, bool, error) {
	if ev.Payload == nil {
		ev.Payload = map[string]any{}
	}
	payloadJSON, _ := json.Marshal(ev.Payload)
	var createdID string
	err := s.pool.QueryRow(ctx, `
INSERT INTO im_callback_events (id, integration_id, platform, idempotency_key, action_type, entity_type, entity_id, actor_external_id, payload, status, result_message)
VALUES (gen_random_uuid(), $1::uuid, $2, $3, $4, $5, $6, $7, $8::jsonb, $9, $10)
ON CONFLICT (idempotency_key) DO NOTHING
RETURNING id::text
`, ev.IntegrationID, ev.Platform, ev.IdempotencyKey, ev.ActionType, ev.EntityType, ev.EntityID, ev.ActorExternalID, payloadJSON, ev.Status, ev.ResultMessage).Scan(&createdID)
	created := true
	if errors.Is(err, pgx.ErrNoRows) {
		created = false
	} else if err != nil {
		return IMCallbackEvent{}, false, err
	}
	var out IMCallbackEvent
	var raw []byte
	err = s.pool.QueryRow(ctx, `SELECT id::text, integration_id::text, platform, idempotency_key, action_type, entity_type, entity_id, actor_external_id, payload, status, result_message, created_at FROM im_callback_events WHERE idempotency_key=$1`, ev.IdempotencyKey).
		Scan(&out.ID, &out.IntegrationID, &out.Platform, &out.IdempotencyKey, &out.ActionType, &out.EntityType, &out.EntityID, &out.ActorExternalID, &raw, &out.Status, &out.ResultMessage, &out.CreatedAt)
	if err != nil {
		return IMCallbackEvent{}, false, err
	}
	_ = json.Unmarshal(raw, &out.Payload)
	return out, created, nil
}

// ListIMCallbackEvents returns recent IM interactive card callbacks newest first.
func (s *Store) ListIMCallbackEvents(ctx context.Context, limit int) ([]IMCallbackEvent, error) {
	if limit <= 0 || limit > 200 {
		limit = 50
	}
	rows, err := s.pool.Query(ctx, `SELECT id::text, integration_id::text, platform, idempotency_key, action_type, entity_type, entity_id, actor_external_id, payload, status, result_message, created_at FROM im_callback_events ORDER BY created_at DESC LIMIT $1`, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := []IMCallbackEvent{}
	for rows.Next() {
		var ev IMCallbackEvent
		var raw []byte
		if err := rows.Scan(&ev.ID, &ev.IntegrationID, &ev.Platform, &ev.IdempotencyKey, &ev.ActionType, &ev.EntityType, &ev.EntityID, &ev.ActorExternalID, &raw, &ev.Status, &ev.ResultMessage, &ev.CreatedAt); err != nil {
			return nil, err
		}
		_ = json.Unmarshal(raw, &ev.Payload)
		items = append(items, ev)
	}
	return items, rows.Err()
}
