package store

import (
	"context"
	"encoding/json"
	"math"
	"sort"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// PortfolioRiskProject is one project visible to the caller in the portfolio
// risk overview.
type PortfolioRiskProject struct {
	ID          string  `json:"id"`
	Name        string  `json:"name"`
	Key         string  `json:"key"`
	PortfolioID *string `json:"portfolio_id"`
}

// PortfolioRiskTeam is one team visible to the caller, with the visible
// projects it is attached to.
type PortfolioRiskTeam struct {
	ID          string   `json:"id"`
	Name        string   `json:"name"`
	Key         string   `json:"key"`
	PortfolioID *string  `json:"portfolio_id"`
	ProjectIDs  []string `json:"project_ids"`
}

// PortfolioWIPBottleneck is one status bucket whose WIP count is assessed
// against a board column limit or the built-in WIP threshold.
type PortfolioWIPBottleneck struct {
	Scope       string  `json:"scope"`
	ProjectID   *string `json:"project_id"`
	ProjectName *string `json:"project_name"`
	TeamID      *string `json:"team_id"`
	TeamName    *string `json:"team_name"`
	Status      string  `json:"status"`
	Count       int     `json:"count"`
	WIPLimit    *int    `json:"wip_limit"`
	OverLimit   bool    `json:"over_limit"`
	OverBy      int     `json:"over_by"`
	LimitSource string  `json:"limit_source"`
}

// PortfolioRiskItem is one active risk alert in a visible project.
type PortfolioRiskItem struct {
	ID              string    `json:"id"`
	ProjectID       string    `json:"project_id"`
	ProjectName     string    `json:"project_name"`
	RiskType        string    `json:"risk_type"`
	Severity        string    `json:"severity"`
	Title           string    `json:"title"`
	Status          string    `json:"status"`
	SuggestedAction string    `json:"suggested_action"`
	CreatedAt       time.Time `json:"created_at"`
}

// PortfolioGateBlock is one blocked DoD/spec gate event in a visible project.
type PortfolioGateBlock struct {
	ID             string          `json:"id"`
	ProjectID      string          `json:"project_id"`
	ProjectName    string          `json:"project_name"`
	WorkItemID     string          `json:"work_item_id"`
	GateType       string          `json:"gate_type"`
	Outcome        string          `json:"outcome"`
	TargetStatus   string          `json:"target_status"`
	MissingClauses json.RawMessage `json:"missing_clauses"`
	Reason         string          `json:"reason"`
	CreatedAt      time.Time       `json:"created_at"`
}

// PortfolioPilotBenefit is the batched pilot benefit metric set for one
// visible project.
type PortfolioPilotBenefit struct {
	ProjectID                 string  `json:"project_id"`
	ProjectName               string  `json:"project_name"`
	MergedPRCount             int     `json:"merged_pr_count"`
	AIAssistedPRCount         int     `json:"ai_assisted_pr_count"`
	AIAssistedMergedPRCount   int     `json:"ai_assisted_merged_pr_count"`
	PendingReviewBacklog      int     `json:"pending_review_backlog"`
	TotalLinesChanged         int     `json:"total_lines_changed"`
	TotalReworkLines14d       int     `json:"total_rework_lines_14d"`
	ReworkRate14dPct          float64 `json:"rework_rate_14d_pct"`
	ReviewLeadTimeMedianHours float64 `json:"review_lead_time_median_hours"`
	ReviewLeadTimeP90Hours    float64 `json:"review_lead_time_p90_hours"`
	AIAssistedAdoptionPct     float64 `json:"ai_assisted_adoption_pct"`
}

// PortfolioProjectSummary combines WIP, risk, gate and pilot counts for a
// visible project.
type PortfolioProjectSummary struct {
	ProjectID          string  `json:"project_id"`
	Name               string  `json:"name"`
	Key                string  `json:"key"`
	PortfolioID        *string `json:"portfolio_id"`
	WIPTotal           int     `json:"wip_total"`
	WIPInProgress      int     `json:"wip_in_progress"`
	WIPOverLimitCount  int     `json:"wip_over_limit_count"`
	ActiveRiskCount    int     `json:"active_risk_count"`
	HighRiskCount      int     `json:"high_risk_count"`
	GateBlockedCount   int     `json:"gate_blocked_count"`
	MergedPRCount      int     `json:"merged_pr_count"`
	PendingReviewCount int     `json:"pending_review_backlog"`
}

// PortfolioTeamSummary combines WIP, risk and gate counts for a visible team.
type PortfolioTeamSummary struct {
	TeamID            string   `json:"team_id"`
	Name              string   `json:"name"`
	Key               string   `json:"key"`
	PortfolioID       *string  `json:"portfolio_id"`
	ProjectIDs        []string `json:"project_ids"`
	WIPTotal          int      `json:"wip_total"`
	WIPOverLimitCount int      `json:"wip_over_limit_count"`
	ActiveRiskCount   int      `json:"active_risk_count"`
	GateBlockedCount  int      `json:"gate_blocked_count"`
}

// PortfolioRisksSummary is the cross-project aggregate shown at the top of the
// portfolio risk overview.
type PortfolioRisksSummary struct {
	VisibleProjectCount       int     `json:"visible_project_count"`
	VisibleTeamCount          int     `json:"visible_team_count"`
	WIPTotal                  int     `json:"wip_total"`
	WIPOverLimitCount         int     `json:"wip_over_limit_count"`
	WIPBottleneckCount        int     `json:"wip_bottleneck_count"`
	ActiveRiskCount           int     `json:"active_risk_count"`
	CriticalRiskCount         int     `json:"critical_risk_count"`
	HighRiskCount             int     `json:"high_risk_count"`
	GateBlockedCount          int     `json:"gate_blocked_count"`
	DoDBlockedCount           int     `json:"dod_blocked_count"`
	SpecGateBlockedCount      int     `json:"spec_gate_blocked_count"`
	GateWaivedCount           int     `json:"gate_waived_count"`
	MergedPRCount             int     `json:"merged_pr_count"`
	AIAssistedPRCount         int     `json:"ai_assisted_pr_count"`
	AIAssistedMergedPRCount   int     `json:"ai_assisted_merged_pr_count"`
	PendingReviewBacklog      int     `json:"pending_review_backlog"`
	TotalLinesChanged         int     `json:"total_lines_changed"`
	TotalReworkLines14d       int     `json:"total_rework_lines_14d"`
	ReworkRate14dPct          float64 `json:"rework_rate_14d_pct"`
	ReviewLeadTimeMedianHours float64 `json:"review_lead_time_median_hours"`
	ReviewLeadTimeP90Hours    float64 `json:"review_lead_time_p90_hours"`
}

// PortfolioRisksReport is the complete portfolio risk overview payload.
type PortfolioRisksReport struct {
	GeneratedAt    time.Time                 `json:"generated_at"`
	WindowDays     int                       `json:"window_days"`
	Projects       []PortfolioProjectSummary `json:"projects"`
	Teams          []PortfolioTeamSummary    `json:"teams"`
	WIPBottlenecks []PortfolioWIPBottleneck  `json:"wip_bottlenecks"`
	Risks          []PortfolioRiskItem       `json:"risks"`
	GateBlocks     []PortfolioGateBlock      `json:"gate_blocks"`
	PilotBenefits  []PortfolioPilotBenefit   `json:"pilot_benefits"`
	Summary        PortfolioRisksSummary     `json:"summary"`
}

var portfolioDefaultWIPLimits = map[string]int{
	"needs_triage":       20,
	"needs_review":       15,
	"ready_for_planning": 20,
	"in_progress":        10,
	"needs_validation":   8,
}

func portfolioActiveStatus(status string) bool {
	switch strings.ToLower(status) {
	case "done", "closed", "cancelled", "completed", "rejected", "archived":
		return false
	}
	return true
}

func portfolioVisibleProjects(ctx context.Context, q pgxQuerier, userID string, admin bool, org string, limit int) ([]PortfolioRiskProject, error) {
	rows, err := q.Query(ctx, `SELECT p.id::text, p.name, p.key, p.portfolio_id::text
		FROM projects p
		WHERE ($1::bool OR p.owner_id = $2::uuid
		   OR EXISTS (SELECT 1 FROM project_members pm WHERE pm.project_id = p.id AND pm.user_id = $2::uuid))
		  AND ($4::text = '' OR p.organization_id = $4::uuid)
		  AND lower(p.status) <> 'archived'
		ORDER BY p.created_at DESC, p.id DESC
		LIMIT $3`, admin, userID, limit, org)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []PortfolioRiskProject{}
	for rows.Next() {
		var p PortfolioRiskProject
		if err := rows.Scan(&p.ID, &p.Name, &p.Key, &p.PortfolioID); err != nil {
			return nil, err
		}
		out = append(out, p)
	}
	return out, rows.Err()
}

func portfolioVisibleTeams(ctx context.Context, q pgxQuerier, userID string, admin bool, org string, limit int) ([]PortfolioRiskTeam, error) {
	rows, err := q.Query(ctx, `WITH visible_projects AS (
			SELECT p.id FROM projects p
			WHERE ($1::bool OR p.owner_id = $2::uuid
			   OR EXISTS (SELECT 1 FROM project_members pm WHERE pm.project_id = p.id AND pm.user_id = $2::uuid))
			  AND ($4::text = '' OR p.organization_id = $4::uuid)
			  AND lower(p.status) <> 'archived'
			ORDER BY p.created_at DESC, p.id DESC
			LIMIT $3
		)
		SELECT t.id::text, t.name, t.key, t.portfolio_id::text,
			COALESCE(array_agg(DISTINCT pt.project_id::text) FILTER (WHERE pt.project_id IS NOT NULL), '{}') AS project_ids
		FROM teams t
		LEFT JOIN project_teams pt ON pt.team_id = t.id AND pt.project_id IN (SELECT id FROM visible_projects)
		WHERE ($1::bool
		   OR EXISTS (SELECT 1 FROM team_members tm WHERE tm.team_id = t.id AND tm.user_id = $2::uuid)
		   OR EXISTS (SELECT 1 FROM project_teams pt2 WHERE pt2.team_id = t.id AND pt2.project_id IN (SELECT id FROM visible_projects)))
		  AND lower(t.status) <> 'archived'
		  AND ($4::text = ''
		    OR EXISTS (SELECT 1 FROM organization_portfolios op WHERE op.portfolio_id = t.portfolio_id AND op.organization_id = $4::uuid)
		    OR EXISTS (SELECT 1 FROM project_teams pt3 JOIN projects p3 ON p3.id = pt3.project_id WHERE pt3.team_id = t.id AND p3.organization_id = $4::uuid))
		GROUP BY t.id, t.name, t.key, t.portfolio_id, t.created_at
		ORDER BY t.created_at DESC, t.id DESC
		LIMIT $3`, admin, userID, limit, org)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []PortfolioRiskTeam{}
	for rows.Next() {
		var t PortfolioRiskTeam
		if err := rows.Scan(&t.ID, &t.Name, &t.Key, &t.PortfolioID, &t.ProjectIDs); err != nil {
			return nil, err
		}
		if t.ProjectIDs == nil {
			t.ProjectIDs = []string{}
		}
		out = append(out, t)
	}
	return out, rows.Err()
}

// pgxQuerier is the narrow query surface the read-only portfolio report needs.
type pgxQuerier interface {
	Query(ctx context.Context, sql string, args ...any) (pgx.Rows, error)
}

type portfolioWIPRow struct {
	ProjectID string
	TeamID    string
	Status    string
	Count     int
}

func portfolioWIPRows(ctx context.Context, q pgxQuerier, projectIDs, teamIDs []string) ([]portfolioWIPRow, error) {
	rows, err := q.Query(ctx, `SELECT COALESCE(w.project_id::text, ''),
			CASE WHEN w.team_id = ANY($2::uuid[]) THEN w.team_id::text ELSE '' END,
			w.status, count(*)::int
		FROM work_items w
		WHERE (w.project_id = ANY($1::uuid[]) OR (w.project_id IS NULL AND w.team_id = ANY($2::uuid[])))
		  AND lower(w.status) NOT IN ('done', 'closed', 'cancelled', 'completed', 'rejected', 'archived')
		GROUP BY 1, 2, 3
		ORDER BY 4 DESC, 3 ASC
		LIMIT 1000`, projectIDs, teamIDs)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []portfolioWIPRow{}
	for rows.Next() {
		var row portfolioWIPRow
		if err := rows.Scan(&row.ProjectID, &row.TeamID, &row.Status, &row.Count); err != nil {
			return nil, err
		}
		out = append(out, row)
	}
	return out, rows.Err()
}

type portfolioKanbanLimit struct {
	ProjectID string
	Column    string
	StatusKey string
	Statuses  []string
	WIPLimit  int
}

func portfolioKanbanLimits(ctx context.Context, q pgxQuerier, projectIDs []string) ([]portfolioKanbanLimit, error) {
	rows, err := q.Query(ctx, `SELECT b.project_id::text, c.name, c.status_key, c.wip_limit,
			COALESCE(array(SELECT jsonb_array_elements_text(COALESCE(c.statuses::jsonb, '[]'::jsonb))), '{}')
		FROM kanban_boards b
		JOIN kanban_columns c ON c.board_id = b.id
		WHERE b.project_id = ANY($1::uuid[]) AND b.is_active
		  AND c.wip_limit IS NOT NULL AND c.wip_limit > 0
		ORDER BY b.project_id, c.sort_order, c.id
		LIMIT 1000`, projectIDs)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []portfolioKanbanLimit{}
	for rows.Next() {
		var row portfolioKanbanLimit
		if err := rows.Scan(&row.ProjectID, &row.Column, &row.StatusKey, &row.WIPLimit, &row.Statuses); err != nil {
			return nil, err
		}
		out = append(out, row)
	}
	return out, rows.Err()
}

type portfolioRiskAggregate struct {
	ProjectID string
	Severity  string
	Count     int
}

func portfolioRiskAggregates(ctx context.Context, q pgxQuerier, projectIDs []string) ([]portfolioRiskAggregate, error) {
	rows, err := q.Query(ctx, `SELECT project_id::text, severity, count(*)::int
		FROM risk_alerts
		WHERE project_id = ANY($1::uuid[]) AND status = 'active'
		GROUP BY 1, 2`, projectIDs)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []portfolioRiskAggregate{}
	for rows.Next() {
		var row portfolioRiskAggregate
		if err := rows.Scan(&row.ProjectID, &row.Severity, &row.Count); err != nil {
			return nil, err
		}
		out = append(out, row)
	}
	return out, rows.Err()
}

func portfolioRiskItems(ctx context.Context, q pgxQuerier, projectIDs []string, limit int) ([]PortfolioRiskItem, error) {
	rows, err := q.Query(ctx, `SELECT r.id::text, r.project_id::text, p.name, r.risk_type, r.severity,
			r.title, r.status, COALESCE(r.suggested_action, ''), r.created_at
		FROM risk_alerts r
		JOIN projects p ON p.id = r.project_id
		WHERE r.project_id = ANY($1::uuid[]) AND r.status = 'active'
		ORDER BY CASE r.severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 WHEN 'low' THEN 3 ELSE 4 END,
			r.created_at DESC, r.id DESC
		LIMIT $2`, projectIDs, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []PortfolioRiskItem{}
	for rows.Next() {
		var item PortfolioRiskItem
		if err := rows.Scan(&item.ID, &item.ProjectID, &item.ProjectName, &item.RiskType, &item.Severity,
			&item.Title, &item.Status, &item.SuggestedAction, &item.CreatedAt); err != nil {
			return nil, err
		}
		out = append(out, item)
	}
	return out, rows.Err()
}

type portfolioGateAggregate struct {
	ProjectID string
	GateType  string
	Outcome   string
	Count     int
}

func portfolioGateAggregates(ctx context.Context, q pgxQuerier, projectIDs []string, cutoff time.Time) ([]portfolioGateAggregate, error) {
	rows, err := q.Query(ctx, `SELECT project_id::text, gate_type, outcome, count(*)::int
		FROM dod_gate_events
		WHERE project_id = ANY($1::uuid[]) AND created_at >= $2 AND outcome IN ('blocked', 'waived')
		GROUP BY 1, 2, 3`, projectIDs, cutoff)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []portfolioGateAggregate{}
	for rows.Next() {
		var row portfolioGateAggregate
		if err := rows.Scan(&row.ProjectID, &row.GateType, &row.Outcome, &row.Count); err != nil {
			return nil, err
		}
		out = append(out, row)
	}
	return out, rows.Err()
}

func portfolioGateBlocks(ctx context.Context, q pgxQuerier, projectIDs []string, cutoff time.Time, limit int) ([]PortfolioGateBlock, error) {
	rows, err := q.Query(ctx, `SELECT e.id::text, e.project_id::text, p.name, e.work_item_id::text,
			e.gate_type, e.outcome, e.target_status, e.missing_clauses, e.reason, e.created_at
		FROM dod_gate_events e
		JOIN projects p ON p.id = e.project_id
		WHERE e.project_id = ANY($1::uuid[]) AND e.created_at >= $2 AND e.outcome = 'blocked'
		ORDER BY e.created_at DESC, e.id DESC
		LIMIT $3`, projectIDs, cutoff, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []PortfolioGateBlock{}
	for rows.Next() {
		var item PortfolioGateBlock
		if err := rows.Scan(&item.ID, &item.ProjectID, &item.ProjectName, &item.WorkItemID,
			&item.GateType, &item.Outcome, &item.TargetStatus, &item.MissingClauses, &item.Reason, &item.CreatedAt); err != nil {
			return nil, err
		}
		if len(item.MissingClauses) == 0 {
			item.MissingClauses = json.RawMessage("[]")
		}
		out = append(out, item)
	}
	return out, rows.Err()
}

type portfolioPilotRow struct {
	ProjectID        string
	MergedPRs        int
	AIAssistedPRs    int
	AIAssistedMerged int
	OpenPRs          int
	LinesChanged     int
	ReworkLines      int
	LeadMedianHours  float64
	LeadP90Hours     float64
}

func portfolioPilotRows(ctx context.Context, q pgxQuerier, projectIDs []string, cutoff time.Time) ([]portfolioPilotRow, error) {
	rows, err := q.Query(ctx, `SELECT project_id::text,
			count(*) FILTER (WHERE state = 'merged')::int,
			count(*) FILTER (WHERE ai_assisted)::int,
			count(*) FILTER (WHERE ai_assisted AND state = 'merged')::int,
			count(*) FILTER (WHERE state = 'open')::int,
			COALESCE(sum(lines_changed) FILTER (WHERE state = 'merged'), 0)::bigint,
			COALESCE(sum(rework_lines_14d) FILTER (WHERE state = 'merged'), 0)::bigint,
			COALESCE(percentile_cont(0.5) WITHIN GROUP (ORDER BY
				CASE WHEN merged_at IS NOT NULL THEN GREATEST(0, extract(epoch FROM (merged_at - opened_at)) / 3600.0) END), 0)::float8,
			COALESCE(percentile_cont(0.9) WITHIN GROUP (ORDER BY
				CASE WHEN merged_at IS NOT NULL THEN GREATEST(0, extract(epoch FROM (merged_at - opened_at)) / 3600.0) END), 0)::float8
		FROM pr_review_metrics
		WHERE project_id = ANY($1::uuid[]) AND opened_at >= $2
		GROUP BY project_id`, projectIDs, cutoff)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []portfolioPilotRow{}
	for rows.Next() {
		var row portfolioPilotRow
		if err := rows.Scan(&row.ProjectID, &row.MergedPRs, &row.AIAssistedPRs, &row.AIAssistedMerged,
			&row.OpenPRs, &row.LinesChanged, &row.ReworkLines, &row.LeadMedianHours, &row.LeadP90Hours); err != nil {
			return nil, err
		}
		out = append(out, row)
	}
	return out, rows.Err()
}

func portfolioRound2(value float64) float64 {
	return math.Round(value*100) / 100
}

// BuildPortfolioRisksReport aggregates the caller's visible projects and teams
// in a fixed number of batched queries: no per-project query loops.
func (s *Store) BuildPortfolioRisksReport(ctx context.Context, p authz.Principal, windowDays, limit int) (PortfolioRisksReport, error) {
	windowDays, limit = portfolioNormalizeWindow(windowDays, limit)
	report := newPortfolioRisksReport(windowDays)
	// Strict organizations confine the aggregation to their own projects and
	// teams: the membership predicate alone would aggregate another tenant's
	// work items and pilot benefit for a member of both organizations.
	org, err := s.OrgScope(ctx, p)
	if err != nil {
		return report, err
	}
	projects, err := portfolioVisibleProjects(ctx, s.pool, p.UserID, p.IsAdmin, org, limit)
	if err != nil {
		return report, err
	}
	teams, err := portfolioVisibleTeams(ctx, s.pool, p.UserID, p.IsAdmin, org, limit)
	if err != nil {
		return report, err
	}
	projectIDs, projectByID := portfolioProjectIndex(projects)
	teamIDs, teamByID := portfolioTeamIndex(teams)
	if len(projectIDs) == 0 && len(teamIDs) == 0 {
		return report, nil
	}
	cutoff := time.Now().AddDate(0, 0, -windowDays)
	wipRows, kanban, err := portfolioLoadWIPData(ctx, s.pool, projectIDs, teamIDs)
	if err != nil {
		return report, err
	}
	riskAggs, risks, err := portfolioLoadRiskData(ctx, s.pool, projectIDs)
	if err != nil {
		return report, err
	}
	gateAggs, gateBlocks, err := portfolioLoadGateData(ctx, s.pool, projectIDs, cutoff)
	if err != nil {
		return report, err
	}
	pilotRows, err := portfolioPilotRows(ctx, s.pool, projectIDs, cutoff)
	if err != nil {
		return report, err
	}
	projectWIP, teamWIP := portfolioWIPAggregates(wipRows, projectByID, teamByID)
	projectSummaries, projectIndex := portfolioInitProjectSummaries(&report, projects)
	applyPortfolioProjectWIP(&report, projects, projectSummaries, projectIndex, projectWIP, portfolioKanbanLimitIndex(kanban))
	applyPortfolioTeamWIP(&report, teams, teamWIP)
	riskByProject := applyPortfolioRiskAggregates(&report, riskAggs, projectSummaries, projectIndex)
	gateBlockByProject := applyPortfolioGateAggregates(&report, gateAggs, projectIndex)
	applyPortfolioTeamRiskCounts(&report, riskByProject, gateBlockByProject)
	applyPortfolioPilotRows(&report, projects, pilotRows, projectIndex)
	report.Risks = risks
	report.GateBlocks = gateBlocks
	report.Summary.VisibleProjectCount = len(projects)
	report.Summary.VisibleTeamCount = len(teams)
	return report, nil
}

func portfolioNormalizeWindow(windowDays, limit int) (int, int) {
	if windowDays <= 0 {
		windowDays = 30
	}
	if limit <= 0 || limit > 200 {
		limit = 100
	}
	return windowDays, limit
}

func newPortfolioRisksReport(windowDays int) PortfolioRisksReport {
	return PortfolioRisksReport{
		GeneratedAt:    time.Now().UTC(),
		WindowDays:     windowDays,
		Projects:       []PortfolioProjectSummary{},
		Teams:          []PortfolioTeamSummary{},
		WIPBottlenecks: []PortfolioWIPBottleneck{},
		Risks:          []PortfolioRiskItem{},
		GateBlocks:     []PortfolioGateBlock{},
		PilotBenefits:  []PortfolioPilotBenefit{},
	}
}

func portfolioProjectIndex(projects []PortfolioRiskProject) ([]string, map[string]PortfolioRiskProject) {
	ids := make([]string, 0, len(projects))
	byID := make(map[string]PortfolioRiskProject, len(projects))
	for _, p := range projects {
		ids = append(ids, p.ID)
		byID[p.ID] = p
	}
	return ids, byID
}

func portfolioTeamIndex(teams []PortfolioRiskTeam) ([]string, map[string]PortfolioRiskTeam) {
	ids := make([]string, 0, len(teams))
	byID := make(map[string]PortfolioRiskTeam, len(teams))
	for _, t := range teams {
		ids = append(ids, t.ID)
		byID[t.ID] = t
	}
	return ids, byID
}

func portfolioLoadWIPData(ctx context.Context, q pgxQuerier, projectIDs, teamIDs []string) ([]portfolioWIPRow, []portfolioKanbanLimit, error) {
	wipRows, err := portfolioWIPRows(ctx, q, projectIDs, teamIDs)
	if err != nil {
		return nil, nil, err
	}
	kanban, err := portfolioKanbanLimits(ctx, q, projectIDs)
	if err != nil {
		return nil, nil, err
	}
	return wipRows, kanban, nil
}

func portfolioLoadRiskData(ctx context.Context, q pgxQuerier, projectIDs []string) ([]portfolioRiskAggregate, []PortfolioRiskItem, error) {
	riskAggs, err := portfolioRiskAggregates(ctx, q, projectIDs)
	if err != nil {
		return nil, nil, err
	}
	risks, err := portfolioRiskItems(ctx, q, projectIDs, 200)
	if err != nil {
		return nil, nil, err
	}
	return riskAggs, risks, nil
}

func portfolioLoadGateData(ctx context.Context, q pgxQuerier, projectIDs []string, cutoff time.Time) ([]portfolioGateAggregate, []PortfolioGateBlock, error) {
	gateAggs, err := portfolioGateAggregates(ctx, q, projectIDs, cutoff)
	if err != nil {
		return nil, nil, err
	}
	gateBlocks, err := portfolioGateBlocks(ctx, q, projectIDs, cutoff, 200)
	if err != nil {
		return nil, nil, err
	}
	return gateAggs, gateBlocks, nil
}

func portfolioKanbanLimitIndex(kanban []portfolioKanbanLimit) map[string]portfolioKanbanLimit {
	index := map[string]portfolioKanbanLimit{}
	for _, row := range kanban {
		statuses := row.Statuses
		if len(statuses) == 0 {
			statuses = []string{row.StatusKey}
		}
		for _, status := range statuses {
			if status == "" {
				continue
			}
			key := row.ProjectID + "\x00" + status
			if _, exists := index[key]; !exists {
				index[key] = row
			}
		}
	}
	return index
}

func portfolioWIPAggregates(rows []portfolioWIPRow, projectByID map[string]PortfolioRiskProject, teamByID map[string]PortfolioRiskTeam) (map[string]map[string]int, map[string]map[string]int) {
	projectWIP := map[string]map[string]int{}
	teamWIP := map[string]map[string]int{}
	for _, row := range rows {
		if !portfolioActiveStatus(row.Status) {
			continue
		}
		if _, ok := projectByID[row.ProjectID]; ok {
			addPortfolioWIPCount(projectWIP, row.ProjectID, row.Status, row.Count)
		}
		if _, ok := teamByID[row.TeamID]; ok {
			addPortfolioWIPCount(teamWIP, row.TeamID, row.Status, row.Count)
		}
	}
	return projectWIP, teamWIP
}

func addPortfolioWIPCount(target map[string]map[string]int, id, status string, count int) {
	if target[id] == nil {
		target[id] = map[string]int{}
	}
	target[id][status] += count
}

func portfolioInitProjectSummaries(report *PortfolioRisksReport, projects []PortfolioRiskProject) (map[string]*PortfolioProjectSummary, map[string]int) {
	summaries := make(map[string]*PortfolioProjectSummary, len(projects))
	index := make(map[string]int, len(projects))
	for _, p := range projects {
		ps := &PortfolioProjectSummary{ProjectID: p.ID, Name: p.Name, Key: p.Key, PortfolioID: p.PortfolioID}
		summaries[p.ID] = ps
		report.Projects = append(report.Projects, *ps)
		index[p.ID] = len(report.Projects) - 1
	}
	return summaries, index
}

type portfolioProjectBucket struct {
	status string
	count  int
	limit  int
	source string
}

func portfolioProjectBuckets(projectID string, counts map[string]int, limits map[string]portfolioKanbanLimit) []portfolioProjectBucket {
	buckets := map[string]portfolioProjectBucket{}
	for status, count := range counts {
		bucket := portfolioProjectBucket{status: status, count: count}
		if column, ok := limits[projectID+"\x00"+status]; ok {
			bucket.status = portfolioColumnBucketKey(column)
			bucket.limit = column.WIPLimit
			bucket.source = "kanban"
		} else {
			bucket.limit, bucket.source = portfolioDefaultLimit(status)
		}
		key := bucket.source + "\x00" + bucket.status
		if existing, ok := buckets[key]; ok {
			existing.count += count
			buckets[key] = existing
		} else {
			buckets[key] = bucket
		}
	}
	keys := make([]string, 0, len(buckets))
	for key := range buckets {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	out := make([]portfolioProjectBucket, 0, len(keys))
	for _, key := range keys {
		out = append(out, buckets[key])
	}
	return out
}

func portfolioColumnBucketKey(column portfolioKanbanLimit) string {
	if column.StatusKey != "" {
		return column.StatusKey
	}
	return column.Column
}

func portfolioDefaultLimit(status string) (int, string) {
	limit := portfolioDefaultWIPLimits[status]
	if limit <= 0 {
		return 0, "none"
	}
	return limit, "default"
}

func portfolioOverLimit(count, limit int) (bool, int) {
	if limit <= 0 || count <= limit {
		return false, 0
	}
	return true, count - limit
}

func portfolioLimitPtr(limit int) *int {
	if limit <= 0 {
		return nil
	}
	value := limit
	return &value
}

func portfolioSortedStatuses(counts map[string]int) []string {
	statuses := make([]string, 0, len(counts))
	for status := range counts {
		statuses = append(statuses, status)
	}
	sort.Strings(statuses)
	return statuses
}

func applyPortfolioProjectWIP(report *PortfolioRisksReport, projects []PortfolioRiskProject, summaries map[string]*PortfolioProjectSummary, projectIndex map[string]int, projectWIP map[string]map[string]int, limits map[string]portfolioKanbanLimit) {
	for _, p := range projects {
		counts := projectWIP[p.ID]
		for _, bucket := range portfolioProjectBuckets(p.ID, counts, limits) {
			over, overBy := portfolioOverLimit(bucket.count, bucket.limit)
			projectID, projectName := p.ID, p.Name
			report.WIPBottlenecks = append(report.WIPBottlenecks, PortfolioWIPBottleneck{
				Scope: "project", ProjectID: &projectID, ProjectName: &projectName,
				Status: bucket.status, Count: bucket.count, WIPLimit: portfolioLimitPtr(bucket.limit),
				OverLimit: over, OverBy: overBy, LimitSource: bucket.source,
			})
			ps := summaries[p.ID]
			ps.WIPTotal += bucket.count
			if over {
				ps.WIPOverLimitCount++
			}
			report.Summary.WIPTotal += bucket.count
			if over {
				report.Summary.WIPOverLimitCount++
				report.Summary.WIPBottleneckCount++
			}
		}
		if ps := summaries[p.ID]; ps != nil {
			ps.WIPInProgress += counts["in_progress"]
			if idx, ok := projectIndex[p.ID]; ok {
				report.Projects[idx].WIPTotal = ps.WIPTotal
				report.Projects[idx].WIPInProgress = ps.WIPInProgress
				report.Projects[idx].WIPOverLimitCount = ps.WIPOverLimitCount
			}
		}
	}
}

func applyPortfolioTeamWIP(report *PortfolioRisksReport, teams []PortfolioRiskTeam, teamWIP map[string]map[string]int) {
	for _, t := range teams {
		counts := teamWIP[t.ID]
		teamSummary := PortfolioTeamSummary{TeamID: t.ID, Name: t.Name, Key: t.Key, PortfolioID: t.PortfolioID, ProjectIDs: t.ProjectIDs}
		for _, status := range portfolioSortedStatuses(counts) {
			count := counts[status]
			limitValue, source := portfolioDefaultLimit(status)
			over, overBy := portfolioOverLimit(count, limitValue)
			teamID, teamName := t.ID, t.Name
			report.WIPBottlenecks = append(report.WIPBottlenecks, PortfolioWIPBottleneck{
				Scope: "team", TeamID: &teamID, TeamName: &teamName,
				Status: status, Count: count, WIPLimit: portfolioLimitPtr(limitValue),
				OverLimit: over, OverBy: overBy, LimitSource: source,
			})
			teamSummary.WIPTotal += count
			if over {
				teamSummary.WIPOverLimitCount++
				report.Summary.WIPBottleneckCount++
			}
		}
		report.Teams = append(report.Teams, teamSummary)
	}
}

func applyPortfolioRiskAggregates(report *PortfolioRisksReport, aggs []portfolioRiskAggregate, summaries map[string]*PortfolioProjectSummary, projectIndex map[string]int) map[string]int {
	riskByProject := map[string]int{}
	highByProject := map[string]int{}
	for _, agg := range aggs {
		ps := summaries[agg.ProjectID]
		if ps == nil {
			continue
		}
		ps.ActiveRiskCount += agg.Count
		report.Summary.ActiveRiskCount += agg.Count
		riskByProject[agg.ProjectID] += agg.Count
		switch agg.Severity {
		case "critical":
			report.Summary.CriticalRiskCount += agg.Count
			highByProject[agg.ProjectID] += agg.Count
		case "high":
			report.Summary.HighRiskCount += agg.Count
			highByProject[agg.ProjectID] += agg.Count
		}
	}
	for id, count := range highByProject {
		if idx, ok := projectIndex[id]; ok {
			report.Projects[idx].HighRiskCount = count
		}
	}
	for id, count := range riskByProject {
		if idx, ok := projectIndex[id]; ok {
			report.Projects[idx].ActiveRiskCount = count
		}
	}
	return riskByProject
}

func applyPortfolioGateAggregates(report *PortfolioRisksReport, aggs []portfolioGateAggregate, projectIndex map[string]int) map[string]int {
	gateBlockByProject := map[string]int{}
	for _, agg := range aggs {
		if agg.Outcome == "blocked" {
			gateBlockByProject[agg.ProjectID] += agg.Count
			if agg.GateType == "dod_gate" {
				report.Summary.DoDBlockedCount += agg.Count
			} else if agg.GateType == "spec_gate" {
				report.Summary.SpecGateBlockedCount += agg.Count
			}
			report.Summary.GateBlockedCount += agg.Count
		} else if agg.Outcome == "waived" {
			report.Summary.GateWaivedCount += agg.Count
		}
	}
	for id, count := range gateBlockByProject {
		if idx, ok := projectIndex[id]; ok {
			report.Projects[idx].GateBlockedCount = count
		}
	}
	return gateBlockByProject
}

func applyPortfolioTeamRiskCounts(report *PortfolioRisksReport, riskByProject, gateBlockByProject map[string]int) {
	for i := range report.Teams {
		for _, projectID := range report.Teams[i].ProjectIDs {
			report.Teams[i].ActiveRiskCount += riskByProject[projectID]
			report.Teams[i].GateBlockedCount += gateBlockByProject[projectID]
		}
	}
}

func applyPortfolioPilotRows(report *PortfolioRisksReport, projects []PortfolioRiskProject, rows []portfolioPilotRow, projectIndex map[string]int) {
	byProject := map[string]portfolioPilotRow{}
	for _, row := range rows {
		byProject[row.ProjectID] = row
	}
	for _, p := range projects {
		row := byProject[p.ID]
		report.PilotBenefits = append(report.PilotBenefits, portfolioPilotBenefit(p, row))
		report.Summary.MergedPRCount += row.MergedPRs
		report.Summary.AIAssistedPRCount += row.AIAssistedPRs
		report.Summary.AIAssistedMergedPRCount += row.AIAssistedMerged
		report.Summary.PendingReviewBacklog += row.OpenPRs
		report.Summary.TotalLinesChanged += row.LinesChanged
		report.Summary.TotalReworkLines14d += row.ReworkLines
		if idx, ok := projectIndex[p.ID]; ok {
			report.Projects[idx].MergedPRCount = row.MergedPRs
			report.Projects[idx].PendingReviewCount = row.OpenPRs
		}
	}
	if report.Summary.TotalLinesChanged > 0 {
		report.Summary.ReworkRate14dPct = portfolioRound2(float64(report.Summary.TotalReworkLines14d) / float64(report.Summary.TotalLinesChanged) * 100)
	}
	applyPortfolioLeadTimeSummary(report)
}

func portfolioPilotBenefit(p PortfolioRiskProject, row portfolioPilotRow) PortfolioPilotBenefit {
	reworkRate := 0.0
	if row.LinesChanged > 0 {
		reworkRate = portfolioRound2(float64(row.ReworkLines) / float64(row.LinesChanged) * 100)
	}
	adoption := 0.0
	totalPRs := row.MergedPRs + row.OpenPRs
	if totalPRs > 0 {
		adoption = portfolioRound2(float64(row.AIAssistedPRs) / float64(totalPRs) * 100)
	}
	return PortfolioPilotBenefit{
		ProjectID: p.ID, ProjectName: p.Name,
		MergedPRCount: row.MergedPRs, AIAssistedPRCount: row.AIAssistedPRs,
		AIAssistedMergedPRCount: row.AIAssistedMerged, PendingReviewBacklog: row.OpenPRs,
		TotalLinesChanged: row.LinesChanged, TotalReworkLines14d: row.ReworkLines,
		ReworkRate14dPct:          reworkRate,
		ReviewLeadTimeMedianHours: portfolioRound2(row.LeadMedianHours),
		ReviewLeadTimeP90Hours:    portfolioRound2(row.LeadP90Hours),
		AIAssistedAdoptionPct:     adoption,
	}
}

func applyPortfolioLeadTimeSummary(report *PortfolioRisksReport) {
	// Weighted aggregate of lead times is not well-defined; report the max of
	// the project medians/P90s as a conservative portfolio signal.
	for _, benefit := range report.PilotBenefits {
		if benefit.ReviewLeadTimeMedianHours > report.Summary.ReviewLeadTimeMedianHours {
			report.Summary.ReviewLeadTimeMedianHours = benefit.ReviewLeadTimeMedianHours
		}
		if benefit.ReviewLeadTimeP90Hours > report.Summary.ReviewLeadTimeP90Hours {
			report.Summary.ReviewLeadTimeP90Hours = benefit.ReviewLeadTimeP90Hours
		}
	}
}
