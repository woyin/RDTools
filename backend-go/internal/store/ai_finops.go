package store

import (
	"context"
	"errors"
	"fmt"
	"math"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// AI FinOps cost status values (E25). The report never substitutes a zero for
// a missing figure: a window without usage rows is "no_data", usage rows
// without a measured cost are "unknown" (estimated_cost_usd only sums the
// measured rows), and only a fully measured window is "known".
const (
	FinOpsCostStatusKnown   = "known"
	FinOpsCostStatusUnknown = "unknown"
	FinOpsCostStatusNoData  = "no_data"
)

// AI effort sources. Hours with source "rework" are attributed as rework so
// rework cost can be separated from regular labour; any other source is
// regular labour only.
const (
	AIEffortSourceManual = "manual"
	AIEffortSourceRework = "rework"
)

const (
	aiEffortMaxHours     = 1000.0
	aiEffortDefaultLimit = 50
	aiEffortMaxLimit     = 200
	aiEffortNoteMaxRunes = 2000
	aiEffortSourceMaxLen = 30
	aiBenefitRateMax     = 9999999999.99
)

// AIEffortInput is one recorded block of human effort on a project (E25).
type AIEffortInput struct {
	ID         string    `json:"id"`
	ProjectID  string    `json:"project_id"`
	WorkItemID *string   `json:"work_item_id"`
	SprintID   *string   `json:"sprint_id"`
	UserID     *string   `json:"user_id"`
	Hours      float64   `json:"hours"`
	Source     string    `json:"source"`
	OccurredOn string    `json:"occurred_on"`
	Note       string    `json:"note"`
	CreatedBy  *string   `json:"created_by"`
	CreatedAt  time.Time `json:"created_at"`
	UpdatedAt  time.Time `json:"updated_at"`
}

// AIEffortInputFilter narrows the AI effort input listing.
type AIEffortInputFilter struct {
	From       string
	To         string
	WorkItemID string
	SprintID   string
	Limit      int
}

// ProjectAIFinOpsReport is the E25 cost / labour / rework / benefit report.
//
// Calculation notes (also recorded in the delivery notes for
// docs/coding-governance.md):
//   - cost_status: "no_data" when the window has no ai_usage_records rows,
//     "unknown" when at least one row lacks a measured cost (cost_usd IS NULL
//     or measurement_status <> 'measured'), otherwise "known".
//   - estimated_cost_usd sums the measured rows only; it is null for "no_data".
//   - labor_hours sums ai_effort_inputs.hours in the window; rework_hours sums
//     the subset with source = "rework".
//   - labor_cost_usd = labor_hours * benefit_hourly_rate_usd (null when the
//     rate is unset); rework_cost_usd = rework_hours * rate (null likewise).
//   - adoption_rate_pct = drafts_adopted / drafts_generated * 100 (null when
//     no draft was generated).
//   - saved_hours = labor_hours * adoption_rate_pct / 100 (null when the
//     adoption rate is unknown).
//   - net_benefit_usd = saved_hours * benefit_hourly_rate_usd -
//     estimated_cost_usd (null unless the rate is set and cost_status is
//     "known"); roi_pct = net_benefit_usd / estimated_cost_usd * 100 (null
//     when net_benefit_usd is null or estimated_cost_usd is zero).
type ProjectAIFinOpsReport struct {
	ProjectID               string   `json:"project_id"`
	WindowDays              int      `json:"window_days"`
	TotalAITokens           int64    `json:"total_ai_tokens"`
	EstimatedCostUSD        *float64 `json:"estimated_cost_usd"`
	CostStatus              string   `json:"cost_status"`
	DraftsGenerated         int      `json:"drafts_generated"`
	DraftsAdopted           int      `json:"drafts_adopted"`
	AdoptionRatePct         *float64 `json:"adoption_rate_pct"`
	CompletedWorkItems      int      `json:"completed_work_items"`
	CostPerCompletedItemUSD *float64 `json:"cost_per_completed_item_usd"`
	ReworkRate14dPct        float64  `json:"rework_rate_14d_pct"`
	DoDBlockedCount         int      `json:"dod_blocked_count"`
	LaborHours              float64  `json:"labor_hours"`
	LaborCostUSD            *float64 `json:"labor_cost_usd"`
	ReworkHours             float64  `json:"rework_hours"`
	ReworkCostUSD           *float64 `json:"rework_cost_usd"`
	SavedHours              *float64 `json:"saved_hours"`
	NetBenefitUSD           *float64 `json:"net_benefit_usd"`
	ROIPct                  *float64 `json:"roi_pct"`
	BenefitHourlyRateUSD    *float64 `json:"benefit_hourly_rate_usd"`
	EffortInputCount        int      `json:"effort_input_count"`
}

// EnsureProjectOrgAccess refuses a project that lies outside the caller's
// strict organization. Callers map the error onto 404 so a cross-organization
// probe cannot tell a missing project from a forbidden one.
func (s *Store) EnsureProjectOrgAccess(ctx context.Context, p authz.Principal, projectID string) error {
	return s.ensureOrgProject(ctx, p, projectID)
}

// CanViewAIFinOps reports whether the caller holds the explicit ai_finops view
// grant for the project (platform administrators pass, owners do not).
func (s *Store) CanViewAIFinOps(ctx context.Context, p authz.Principal, projectID string) (bool, error) {
	err := authz.EnsureProjectPermission(ctx, s.pool, p, &projectID, authz.ResourceAIFinOps, authz.ActionView)
	if err == nil {
		return true, nil
	}
	if errors.Is(err, authz.ErrPermissionDenied) || errors.Is(err, authz.ErrNotProjectMember) || errors.Is(err, authz.ErrProjectNotFound) {
		return false, nil
	}
	return false, err
}

// StripFinOpsMetrics removes the financial segment from a report metrics map
// so a caller without the explicit ai_finops grant never receives cost,
// labour, rework or benefit figures. Non-financial metrics are preserved.
func StripFinOpsMetrics(metrics map[string]any) {
	if metrics == nil {
		return
	}
	delete(metrics, "finops")
	if pilot, ok := metrics["pilot"].(map[string]any); ok {
		delete(pilot, "finops")
	}
}

func finOpsRound(value float64, places int) float64 {
	scale := math.Pow10(places)
	return math.Round(value*scale) / scale
}

func finOpsPtr(value float64) *float64 { return &value }

// aiEffortOptionalUUID normalises an optional uuid pointer, treating an empty
// string as absent.
func aiEffortOptionalUUID(value *string) *string {
	if value == nil {
		return nil
	}
	trimmed := strings.TrimSpace(*value)
	if trimmed == "" {
		return nil
	}
	return &trimmed
}

const aiEffortInputColumns = `id::text, project_id::text, work_item_id::text, sprint_id::text, user_id::text,
	hours::float8, source, to_char(occurred_on, 'YYYY-MM-DD'), note, created_by::text, created_at, updated_at`

func scanAIEffortInput(row pgx.Row) (AIEffortInput, error) {
	var in AIEffortInput
	err := row.Scan(&in.ID, &in.ProjectID, &in.WorkItemID, &in.SprintID, &in.UserID,
		&in.Hours, &in.Source, &in.OccurredOn, &in.Note, &in.CreatedBy, &in.CreatedAt, &in.UpdatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return AIEffortInput{}, RuleError{Status: 404, Detail: "人工投入记录不存在"}
	}
	if err != nil {
		return AIEffortInput{}, err
	}
	in.Hours = finOpsRound(in.Hours, 2)
	return in, nil
}

// validateAIEffortInput normalises the optional fields and checks the values
// and project bindings of one effort input.
func (s *Store) validateAIEffortInput(ctx context.Context, q Querier, in *AIEffortInput) error {
	in.ProjectID = strings.TrimSpace(in.ProjectID)
	in.WorkItemID = aiEffortOptionalUUID(in.WorkItemID)
	in.SprintID = aiEffortOptionalUUID(in.SprintID)
	in.UserID = aiEffortOptionalUUID(in.UserID)
	if math.IsNaN(in.Hours) || math.IsInf(in.Hours, 0) || in.Hours <= 0 || in.Hours > aiEffortMaxHours {
		return RuleError{Status: 422, Detail: "hours 必须大于 0 且不超过 1000"}
	}
	in.Hours = finOpsRound(in.Hours, 2)
	if in.Hours <= 0 {
		return RuleError{Status: 422, Detail: "hours 必须大于 0 且不超过 1000"}
	}
	if _, err := time.Parse(time.DateOnly, in.OccurredOn); err != nil {
		return RuleError{Status: 422, Detail: "occurred_on 必须是 YYYY-MM-DD 日期"}
	}
	in.Source = strings.TrimSpace(in.Source)
	if in.Source == "" {
		in.Source = AIEffortSourceManual
	}
	if len(in.Source) > aiEffortSourceMaxLen {
		return RuleError{Status: 422, Detail: "source 长度不能超过 30"}
	}
	in.Note = strings.TrimSpace(in.Note)
	if len([]rune(in.Note)) > aiEffortNoteMaxRunes {
		return RuleError{Status: 422, Detail: "note 长度不能超过 2000"}
	}
	if in.WorkItemID != nil {
		if !automationUUID(*in.WorkItemID) {
			return RuleError{Status: 422, Detail: "work_item_id 必须是有效 UUID"}
		}
		var exists bool
		if err := q.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM work_items WHERE id=$1::uuid AND project_id=$2::uuid)`, *in.WorkItemID, in.ProjectID).Scan(&exists); err != nil {
			return err
		}
		if !exists {
			return RuleError{Status: 422, Detail: "work_item_id 不属于该项目"}
		}
	}
	if in.SprintID != nil {
		if !automationUUID(*in.SprintID) {
			return RuleError{Status: 422, Detail: "sprint_id 必须是有效 UUID"}
		}
		var exists bool
		if err := q.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM sprints WHERE id=$1::uuid AND project_id=$2::uuid)`, *in.SprintID, in.ProjectID).Scan(&exists); err != nil {
			return err
		}
		if !exists {
			return RuleError{Status: 422, Detail: "sprint_id 不属于该项目"}
		}
	}
	if in.UserID != nil {
		if !automationUUID(*in.UserID) {
			return RuleError{Status: 422, Detail: "user_id 必须是有效 UUID"}
		}
		var exists bool
		if err := q.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM users WHERE id=$1::uuid)`, *in.UserID).Scan(&exists); err != nil {
			return err
		}
		if !exists {
			return RuleError{Status: 422, Detail: "user_id 不存在"}
		}
	}
	return nil
}

// CreateAIEffortInput records one human effort entry for a project.
func (s *Store) CreateAIEffortInput(ctx context.Context, p authz.Principal, actor string, in AIEffortInput) (AIEffortInput, error) {
	if err := s.ensureOrgProject(ctx, p, in.ProjectID); err != nil {
		return AIEffortInput{}, err
	}
	if err := s.validateAIEffortInput(ctx, s.pool, &in); err != nil {
		return AIEffortInput{}, err
	}
	var createdBy *string
	if automationUUID(actor) {
		createdBy = &actor
	}
	return scanAIEffortInput(s.pool.QueryRow(ctx, `INSERT INTO ai_effort_inputs (id, project_id, work_item_id, sprint_id, user_id, hours, source, occurred_on, note, created_by)
VALUES (gen_random_uuid(), $1::uuid, $2::uuid, $3::uuid, $4::uuid, $5, $6, $7::date, $8, $9::uuid)
RETURNING `+aiEffortInputColumns, in.ProjectID, in.WorkItemID, in.SprintID, in.UserID, in.Hours, in.Source, in.OccurredOn, in.Note, createdBy))
}

// GetAIEffortInput loads one effort input by id after checking strict
// organization access to its owning project.
func (s *Store) GetAIEffortInput(ctx context.Context, p authz.Principal, id string) (AIEffortInput, error) {
	in, err := scanAIEffortInput(s.pool.QueryRow(ctx, `SELECT `+aiEffortInputColumns+` FROM ai_effort_inputs WHERE id=$1::uuid`, id))
	if err != nil {
		return AIEffortInput{}, err
	}
	if err := s.ensureOrgProject(ctx, p, in.ProjectID); err != nil {
		return AIEffortInput{}, err
	}
	return in, nil
}

// UpdateAIEffortInput replaces the editable fields of one effort input.
func (s *Store) UpdateAIEffortInput(ctx context.Context, p authz.Principal, id string, in AIEffortInput) (AIEffortInput, error) {
	existing, err := s.GetAIEffortInput(ctx, p, id)
	if err != nil {
		return AIEffortInput{}, err
	}
	in.ProjectID = existing.ProjectID
	if err := s.validateAIEffortInput(ctx, s.pool, &in); err != nil {
		return AIEffortInput{}, err
	}
	return scanAIEffortInput(s.pool.QueryRow(ctx, `UPDATE ai_effort_inputs SET work_item_id=$2::uuid, sprint_id=$3::uuid, user_id=$4::uuid, hours=$5, source=$6, occurred_on=$7::date, note=$8, updated_at=now()
WHERE id=$1::uuid RETURNING `+aiEffortInputColumns, id, in.WorkItemID, in.SprintID, in.UserID, in.Hours, in.Source, in.OccurredOn, in.Note))
}

// DeleteAIEffortInput removes one effort input after checking strict
// organization access to its owning project.
func (s *Store) DeleteAIEffortInput(ctx context.Context, p authz.Principal, id string) error {
	if _, err := s.GetAIEffortInput(ctx, p, id); err != nil {
		return err
	}
	tag, err := s.pool.Exec(ctx, `DELETE FROM ai_effort_inputs WHERE id=$1::uuid`, id)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return RuleError{Status: 404, Detail: "人工投入记录不存在"}
	}
	return nil
}

// ListAIEffortInputs lists a project's effort inputs newest first.
func (s *Store) ListAIEffortInputs(ctx context.Context, p authz.Principal, projectID string, f AIEffortInputFilter) ([]AIEffortInput, error) {
	if err := s.ensureOrgProject(ctx, p, projectID); err != nil {
		return nil, err
	}
	if f.Limit == 0 {
		f.Limit = aiEffortDefaultLimit
	}
	if f.Limit < 1 || f.Limit > aiEffortMaxLimit {
		return nil, RuleError{Status: 422, Detail: "limit 必须在 1 到 200 之间"}
	}
	query := `SELECT ` + aiEffortInputColumns + ` FROM ai_effort_inputs WHERE project_id=$1::uuid`
	args := []any{projectID}
	clauses := []struct {
		column string
		value  string
		cast   string
	}{
		{"occurred_on >=", f.From, "::date"},
		{"occurred_on <=", f.To, "::date"},
		{"work_item_id =", f.WorkItemID, "::uuid"},
		{"sprint_id =", f.SprintID, "::uuid"},
	}
	for _, clause := range clauses {
		if clause.value == "" {
			continue
		}
		if clause.cast == "::date" {
			if _, err := time.Parse(time.DateOnly, clause.value); err != nil {
				return nil, RuleError{Status: 422, Detail: "from 与 to 必须是 YYYY-MM-DD 日期"}
			}
		} else if !automationUUID(clause.value) {
			return nil, RuleError{Status: 422, Detail: "work_item_id 与 sprint_id 必须是有效 UUID"}
		}
		args = append(args, clause.value)
		query += fmt.Sprintf(" AND %s $%d%s", clause.column, len(args), clause.cast)
	}
	args = append(args, f.Limit)
	query += fmt.Sprintf(" ORDER BY occurred_on DESC, created_at DESC, id DESC LIMIT $%d", len(args))
	rows, err := s.pool.Query(ctx, query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []AIEffortInput{}
	for rows.Next() {
		in, err := scanAIEffortInput(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, in)
	}
	return out, rows.Err()
}

// SetProjectBenefitRate stores the project's benefit hourly rate (null clears
// it back to "unknown").
func (s *Store) SetProjectBenefitRate(ctx context.Context, p authz.Principal, projectID string, rate *float64) (*float64, error) {
	if err := s.ensureOrgProject(ctx, p, projectID); err != nil {
		return nil, err
	}
	if rate != nil {
		if math.IsNaN(*rate) || math.IsInf(*rate, 0) || *rate < 0 || *rate > aiBenefitRateMax {
			return nil, RuleError{Status: 422, Detail: "benefit_hourly_rate_usd 必须大于等于 0"}
		}
		rounded := finOpsRound(*rate, 2)
		rate = &rounded
	}
	tag, err := s.pool.Exec(ctx, `UPDATE projects SET ai_benefit_hourly_rate_usd=$2, updated_at=now() WHERE id=$1::uuid`, projectID, rate)
	if err != nil {
		return nil, err
	}
	if tag.RowsAffected() == 0 {
		return nil, RuleError{Status: 404, Detail: "项目不存在"}
	}
	return rate, nil
}

// GetProjectBenefitRate reads the project's benefit hourly rate (nil = unset).
func (s *Store) GetProjectBenefitRate(ctx context.Context, p authz.Principal, projectID string) (*float64, error) {
	if err := s.ensureOrgProject(ctx, p, projectID); err != nil {
		return nil, err
	}
	var rate *float64
	err := s.pool.QueryRow(ctx, `SELECT ai_benefit_hourly_rate_usd::float8 FROM projects WHERE id=$1::uuid`, projectID).Scan(&rate)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, RuleError{Status: 404, Detail: "项目不存在"}
	}
	if err != nil {
		return nil, err
	}
	if rate != nil {
		rounded := finOpsRound(*rate, 2)
		rate = &rounded
	}
	return rate, nil
}

// GetProjectAIFinOpsReport aggregates E25 model cost, human effort, rework and
// benefit figures for one project over the trailing window.
func (s *Store) GetProjectAIFinOpsReport(ctx context.Context, p authz.Principal, projectID string, windowDays int) (ProjectAIFinOpsReport, error) {
	if err := s.ensureOrgProject(ctx, p, projectID); err != nil {
		return ProjectAIFinOpsReport{}, err
	}
	if windowDays <= 0 {
		windowDays = 30
	}
	now := time.Now().UTC()
	cutoff := now.AddDate(0, 0, -windowDays)
	today := now.Format(time.DateOnly)
	cutoffDate := cutoff.Format(time.DateOnly)
	out := ProjectAIFinOpsReport{ProjectID: projectID, WindowDays: windowDays}

	var usageRows int
	var unknownRows int
	var estimated float64
	if err := s.pool.QueryRow(ctx, `SELECT count(*), coalesce(sum(total_tokens),0)::bigint,
  coalesce(sum(cost_usd_known),0)::float8, count(*) FILTER (WHERE NOT cost_known)
FROM (
  SELECT total_tokens,
    CASE WHEN cost_usd IS NOT NULL AND measurement_status='measured' THEN cost_usd END AS cost_usd_known,
    (cost_usd IS NOT NULL AND measurement_status='measured') AS cost_known
  FROM ai_usage_records WHERE project_id=$1::uuid AND created_at >= $2
) usage`, projectID, cutoff).Scan(&usageRows, &out.TotalAITokens, &estimated, &unknownRows); err != nil {
		return out, err
	}
	switch {
	case usageRows == 0:
		out.CostStatus = FinOpsCostStatusNoData
	case unknownRows > 0:
		out.CostStatus = FinOpsCostStatusUnknown
		out.EstimatedCostUSD = finOpsPtr(finOpsRound(estimated, 4))
	default:
		out.CostStatus = FinOpsCostStatusKnown
		out.EstimatedCostUSD = finOpsPtr(finOpsRound(estimated, 4))
	}

	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM ai_drafts WHERE project_id=$1::uuid AND created_at >= $2`, projectID, cutoff).Scan(&out.DraftsGenerated); err != nil {
		return out, err
	}
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM ai_draft_adoptions a JOIN ai_drafts d ON d.id=a.draft_id WHERE d.project_id=$1::uuid AND a.decision AND a.created_at >= $2`, projectID, cutoff).Scan(&out.DraftsAdopted); err != nil {
		return out, err
	}
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM work_items WHERE project_id=$1::uuid AND status IN ('done','closed','completed') AND updated_at >= $2`, projectID, cutoff).Scan(&out.CompletedWorkItems); err != nil {
		return out, err
	}
	if err := s.pool.QueryRow(ctx, `SELECT coalesce(sum(hours),0)::float8, count(*), coalesce(sum(hours) FILTER (WHERE source=$4),0)::float8
FROM ai_effort_inputs WHERE project_id=$1::uuid AND occurred_on >= $2::date AND occurred_on <= $3::date`, projectID, cutoffDate, today, AIEffortSourceRework).
		Scan(&out.LaborHours, &out.EffortInputCount, &out.ReworkHours); err != nil {
		return out, err
	}
	out.LaborHours = finOpsRound(out.LaborHours, 2)
	out.ReworkHours = finOpsRound(out.ReworkHours, 2)

	rate, err := s.GetProjectBenefitRate(ctx, p, projectID)
	if err != nil {
		return out, err
	}
	out.BenefitHourlyRateUSD = rate

	gov, err := s.GetAIGovernanceMetrics(ctx, projectID, windowDays)
	if err != nil {
		return out, err
	}
	out.ReworkRate14dPct = gov.ReworkRate14dPct
	out.DoDBlockedCount = gov.DoDBlockedCount

	if out.DraftsGenerated > 0 {
		out.AdoptionRatePct = finOpsPtr(finOpsRound(float64(out.DraftsAdopted)/float64(out.DraftsGenerated)*100, 2))
	}
	if out.CostStatus == FinOpsCostStatusKnown && out.EstimatedCostUSD != nil && out.CompletedWorkItems > 0 {
		out.CostPerCompletedItemUSD = finOpsPtr(finOpsRound(*out.EstimatedCostUSD/float64(out.CompletedWorkItems), 4))
	}
	if rate != nil {
		out.LaborCostUSD = finOpsPtr(finOpsRound(out.LaborHours**rate, 2))
		out.ReworkCostUSD = finOpsPtr(finOpsRound(out.ReworkHours**rate, 2))
	}
	if out.AdoptionRatePct != nil {
		out.SavedHours = finOpsPtr(finOpsRound(out.LaborHours**out.AdoptionRatePct/100, 2))
	}
	if out.SavedHours != nil && rate != nil && out.CostStatus == FinOpsCostStatusKnown && out.EstimatedCostUSD != nil {
		net := finOpsRound(*out.SavedHours**rate-*out.EstimatedCostUSD, 2)
		out.NetBenefitUSD = &net
		if *out.EstimatedCostUSD > 0 {
			out.ROIPct = finOpsPtr(finOpsRound(net / *out.EstimatedCostUSD * 100, 2))
		}
	}
	return out, nil
}
