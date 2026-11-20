package store

import (
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"strconv"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// BudgetReservation is one ai_budget_reservations row the caller keeps open
// while the provider call runs.
type BudgetReservation struct {
	ID      string
	Tokens  int
	CostUSD *float64
}

// aiProjectSettings mirrors the JSON in projects.ai_settings that the Python
// budget code reads.
type aiProjectSettings struct {
	EnabledFeatures    map[string]bool `json:"enabled_features"`
	MonthlyTokenBudget *float64        `json:"monthly_token_budget"`
	MonthlyBudgetUSD   *float64        `json:"monthly_budget_usd"`
}

func decodeAISettings(raw []byte) aiProjectSettings {
	settings := aiProjectSettings{}
	if len(raw) == 0 {
		return settings
	}
	var stored struct {
		EnabledFeatures    map[string]bool `json:"enabled_features"`
		MonthlyTokenBudget *float64        `json:"monthly_token_budget"`
		MonthlyBudgetUSD   json.RawMessage `json:"monthly_budget_usd"`
	}
	if err := json.Unmarshal(raw, &stored); err != nil {
		return settings
	}
	settings.EnabledFeatures = stored.EnabledFeatures
	settings.MonthlyTokenBudget = stored.MonthlyTokenBudget
	// Python persists Decimal amounts as JSON strings; Number accepts both
	// the canonical string and older numeric JSON without discarding gates.
	if len(stored.MonthlyBudgetUSD) > 0 && string(stored.MonthlyBudgetUSD) != "null" {
		var amount json.Number
		if err := json.Unmarshal(stored.MonthlyBudgetUSD, &amount); err == nil {
			if value, err := strconv.ParseFloat(amount.String(), 64); err == nil && !math.IsNaN(value) && !math.IsInf(value, 0) {
				settings.MonthlyBudgetUSD = &value
			}
		}
	}
	return settings
}

// featureEnabled mirrors ai/features.py::is_feature_enabled: a missing entry
// keeps existing projects enabled.
func (settings aiProjectSettings) featureEnabled(featureID string) bool {
	enabled, present := settings.EnabledFeatures[featureID]
	if !present {
		return true
	}
	return enabled
}

// ReserveAIBudget ports budget.py::reserve_ai_budget: lock the project row,
// check the feature gate and the month-to-date limits, then persist one
// reserved row. A nil reservation and nil error mean the project sets no
// budget, exactly like Python returning None.
func (s *Store) ReserveAIBudget(
	ctx context.Context, projectID, featureID string, messages []ai.Message, maxTokens int, model string,
) (*BudgetReservation, error) {
	now := time.Now().UTC()
	period := time.Date(now.Year(), now.Month(), 1, 0, 0, 0, 0, time.UTC)
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer func() { _ = tx.Rollback(ctx) }()

	var rawSettings []byte
	err = tx.QueryRow(ctx,
		`SELECT ai_settings FROM projects WHERE id = $1::uuid FOR UPDATE`, projectID).Scan(&rawSettings)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, authz.ErrProjectNotFound
	}
	if err != nil {
		return nil, err
	}
	settings := decodeAISettings(rawSettings)
	if !settings.featureEnabled(featureID) {
		return nil, &ai.Error{
			Code:    ai.CodeFeatureDisabled,
			Message: "该项目已关闭此 AI 功能",
			Fields:  map[string]any{"feature_id": featureID},
		}
	}
	if settings.MonthlyTokenBudget == nil && settings.MonthlyBudgetUSD == nil {
		return nil, nil
	}
	limits, err := aiUsageTotals(ctx, tx, projectID, period)
	if err != nil {
		return nil, err
	}
	// A USD-only ceiling leaves the token limit nil, exactly like Python.
	if settings.MonthlyTokenBudget != nil {
		tokenLimit := int64(math.Round(*settings.MonthlyTokenBudget))
		limits.TokenLimit = &tokenLimit
	}
	limits.USDLimit = settings.MonthlyBudgetUSD
	plan, err := ai.PlanReservation(limits, messages, maxTokens, model)
	if err != nil {
		return nil, err
	}
	if plan == nil {
		// Both ceilings being absent is handled above; this keeps the contract
		// explicit if the planner ever returns no reservation.
		return nil, nil
	}
	var reservationID string
	err = tx.QueryRow(ctx, `INSERT INTO ai_budget_reservations
		(id, project_id, feature_id, period_start, reserved_tokens, reserved_cost_usd,
		 status, expires_at, created_at, updated_at)
		VALUES (gen_random_uuid(), $1::uuid, $2, $3::date, $4, $5, 'reserved', $6, now(), now())
		RETURNING id::text`,
		projectID, featureID, period.Format("2006-01-02"), plan.Tokens,
		plan.CostUSD, now.Add(10*time.Minute)).Scan(&reservationID)
	if err != nil {
		return nil, err
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, err
	}
	return &BudgetReservation{ID: reservationID, Tokens: plan.Tokens, CostUSD: plan.CostUSD}, nil
}

// aiUsageTotals ports budget.py::_usage_totals over the same three sources:
// unattributed legacy rows, settled reservations of this period and active
// reservations that have not expired.
func aiUsageTotals(ctx context.Context, tx pgx.Tx, projectID string, period time.Time) (ai.BudgetSnapshot, error) {
	limits := ai.BudgetSnapshot{}
	var legacyTokens int64
	var legacyCost *float64
	var legacyCount, legacyPriced int64
	err := tx.QueryRow(ctx, `SELECT COALESCE(SUM(total_tokens), 0), SUM(cost_usd), COUNT(*),
		COUNT(cost_usd) FROM ai_usage_records
		WHERE project_id = $1::uuid AND created_at >= $2 AND budget_reservation_id IS NULL`,
		projectID, period).Scan(&legacyTokens, &legacyCost, &legacyCount, &legacyPriced)
	if err != nil {
		return limits, err
	}
	var settledTokens, activeTokens int64
	var settledCost, activeCost *float64
	var settledCount, settledPriced, activeCount, activePriced int64
	err = tx.QueryRow(ctx, `SELECT COALESCE(SUM(settled_tokens), 0), SUM(settled_cost_usd),
		COUNT(*), COUNT(settled_cost_usd) FROM ai_budget_reservations
		WHERE project_id = $1::uuid AND period_start = $2::date AND status = 'settled'`,
		projectID, period.Format("2006-01-02")).Scan(&settledTokens, &settledCost, &settledCount, &settledPriced)
	if err != nil {
		return limits, err
	}
	err = tx.QueryRow(ctx, `SELECT COALESCE(SUM(reserved_tokens), 0), SUM(reserved_cost_usd),
		COUNT(*), COUNT(reserved_cost_usd) FROM ai_budget_reservations
		WHERE project_id = $1::uuid AND period_start = $2::date AND status = 'reserved'
		AND expires_at > now()`,
		projectID, period.Format("2006-01-02")).Scan(&activeTokens, &activeCost, &activeCount, &activePriced)
	if err != nil {
		return limits, err
	}
	limits.UsedTokens = legacyTokens + settledTokens + activeTokens
	allCount := legacyCount + settledCount + activeCount
	allPriced := legacyPriced + settledPriced + activePriced
	if allCount != allPriced {
		limits.CostUnknown = true
		return limits, nil
	}
	total := 0.0
	for _, cost := range []*float64{legacyCost, settledCost, activeCost} {
		if cost != nil {
			total += *cost
		}
	}
	limits.UsedCostUSD = &total
	return limits, nil
}

// SettleAIBudget ports budget.py::settle_ai_budget. A failed call that
// measured nothing releases the reservation; anything else settles it at the
// measured usage, or at the reserved ceiling when usage was not reported.
func (s *Store) SettleAIBudget(
	ctx context.Context, reservationID string, tokens *int, costUSD *float64, failed bool,
) error {
	if reservationID == "" {
		return nil
	}
	var reservedTokens int
	err := s.pool.QueryRow(ctx, `SELECT reserved_tokens FROM ai_budget_reservations
		WHERE id = $1::uuid AND status = 'reserved' FOR UPDATE`, reservationID).Scan(&reservedTokens)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil
	}
	if err != nil {
		return err
	}
	if failed && tokens == nil && costUSD == nil {
		return s.ReleaseAIBudget(ctx, reservationID)
	}
	settled := reservedTokens
	if tokens != nil {
		settled = *tokens
	}
	_, err = s.pool.Exec(ctx, `UPDATE ai_budget_reservations
		SET status = 'settled', settled_tokens = $2, settled_cost_usd = $3, updated_at = now()
		WHERE id = $1::uuid AND status = 'reserved'`, reservationID, settled, costUSD)
	return err
}

// ReleaseAIBudget ports budget.py::release_ai_budget: only a still-reserved
// row is released, a settled one stays accounted.
func (s *Store) ReleaseAIBudget(ctx context.Context, reservationID string) error {
	if reservationID == "" {
		return nil
	}
	_, err := s.pool.Exec(ctx, `UPDATE ai_budget_reservations
		SET status = 'released', updated_at = now()
		WHERE id = $1::uuid AND status = 'reserved'`, reservationID)
	return err
}

// newCallID returns the ai_usage_records.call_id value: a v4 UUID rendered
// the same way the Python rows render theirs.
func newCallID() string {
	buffer := make([]byte, 16)
	if _, err := rand.Read(buffer); err != nil {
		return fmt.Sprintf("call-%d", time.Now().UTC().UnixNano())
	}
	buffer[6] = (buffer[6] & 0x0f) | 0x40
	buffer[8] = (buffer[8] & 0x3f) | 0x80
	return fmt.Sprintf("%x-%x-%x-%x-%x", buffer[0:4], buffer[4:6], buffer[6:8],
		buffer[8:10], buffer[10:16])
}

// AIUsageInput is the minimal usage record this port writes (design §5.2:
// total_tokens and an optional cost_usd are enough; no per-kind or cache
// fields are collected).
type AIUsageInput struct {
	ProjectID           string
	UserID              *string
	TaskType            string
	FeatureID           string
	BudgetReservationID *string
	SubjectID           *string
	WorkItemID          *string
	DraftID             *string
	Provider            string
	Model               string
	PromptVersion       string
	PromptTokens        *int
	CompletionTokens    *int
	TotalTokens         *int
	LatencyMS           *int
	CostUSD             *float64
	MeasurementStatus   string
	OutcomeStatus       string
	ProviderRequestID   *string
}

// WriteAIUsage appends one ai_usage_records row. It returns the call id so the
// caller can correlate logs without another query.
func (s *Store) WriteAIUsage(ctx context.Context, input AIUsageInput) (string, error) {
	callID := newCallID()
	_, err := s.pool.Exec(ctx, `INSERT INTO ai_usage_records
		(id, call_id, project_id, user_id, task_type, feature_id, budget_reservation_id,
		 subject_id, work_item_id, draft_id, provider, model, prompt_version,
		 prompt_tokens, completion_tokens, total_tokens, latency_ms, pricing_version,
		 cost_usd, measurement_status, allocation_status, outcome_status,
		 provider_request_id, created_at, updated_at)
		VALUES (gen_random_uuid(), $1, $2::uuid, $3::uuid, $4, $5, $6::uuid, $7, $8::uuid,
		 $9::uuid, $10, $11, $12, $13, $14, $15, $16, '2026-q1', $17, $18, 'allocated',
		 $19, $20, now(), now())`,
		callID, input.ProjectID, input.UserID, input.TaskType, input.FeatureID,
		input.BudgetReservationID, input.SubjectID, input.WorkItemID, input.DraftID,
		input.Provider, input.Model, input.PromptVersion, input.PromptTokens,
		input.CompletionTokens, input.TotalTokens, input.LatencyMS, input.CostUSD,
		input.MeasurementStatus, input.OutcomeStatus, input.ProviderRequestID)
	if err != nil {
		return "", err
	}
	return callID, nil
}
