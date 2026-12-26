package store

import (
	"context"
	"encoding/json"
	"errors"
	"math"
	"sort"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// PRReviewMetric is one pull request review observation used for AI governance metrics.
type PRReviewMetric struct {
	ID             string     `json:"id"`
	ProjectID      string     `json:"project_id"`
	WorkItemID     *string    `json:"work_item_id"`
	RepositoryName string     `json:"repository_name"`
	PRNumber       int        `json:"pr_number"`
	PRURL          string     `json:"pr_url"`
	AuthorID       *string    `json:"author_id"`
	ReviewerID     *string    `json:"reviewer_id"`
	AIAssisted     bool       `json:"ai_assisted"`
	State          string     `json:"state"`
	OpenedAt       time.Time  `json:"opened_at"`
	MergedAt       *time.Time `json:"merged_at"`
	LinesChanged   int        `json:"lines_changed"`
	ReworkLines14d int        `json:"rework_lines_14d"`
	CreatedAt      time.Time  `json:"created_at"`
	UpdatedAt      time.Time  `json:"updated_at"`
}

const prReviewMetricColumns = `id, project_id, work_item_id, repository_name, pr_number, pr_url,
	author_id, reviewer_id, ai_assisted, state, opened_at, merged_at,
	lines_changed, rework_lines_14d, created_at, updated_at`

func scanPRReviewMetric(row pgx.Row) (PRReviewMetric, error) {
	var m PRReviewMetric
	err := row.Scan(&m.ID, &m.ProjectID, &m.WorkItemID, &m.RepositoryName, &m.PRNumber,
		&m.PRURL, &m.AuthorID, &m.ReviewerID, &m.AIAssisted, &m.State, &m.OpenedAt,
		&m.MergedAt, &m.LinesChanged, &m.ReworkLines14d, &m.CreatedAt, &m.UpdatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return PRReviewMetric{}, ErrNotFound
	}
	return m, err
}

// UpsertPRReviewMetric inserts or updates a pull request metric keyed by
// project, repository name and PR number, returning the stored row.
func (s *Store) UpsertPRReviewMetric(ctx context.Context, m PRReviewMetric) (PRReviewMetric, error) {
	if m.State == "" {
		m.State = "open"
	}
	if m.OpenedAt.IsZero() {
		m.OpenedAt = time.Now()
	}
	row := s.pool.QueryRow(ctx, `INSERT INTO pr_review_metrics (`+prReviewMetricColumns+`)
		VALUES (coalesce(NULLIF($1,'')::uuid, gen_random_uuid()), $2::uuid, $3::uuid, $4, $5, $6, $7::uuid, $8::uuid,
			$9, $10, $11, $12, $13, $14, now(), now())
		ON CONFLICT (project_id, repository_name, pr_number) DO UPDATE SET
			work_item_id=EXCLUDED.work_item_id, pr_url=EXCLUDED.pr_url,
			author_id=EXCLUDED.author_id, reviewer_id=EXCLUDED.reviewer_id,
			ai_assisted=EXCLUDED.ai_assisted, state=EXCLUDED.state,
			opened_at=EXCLUDED.opened_at, merged_at=EXCLUDED.merged_at,
			lines_changed=EXCLUDED.lines_changed, rework_lines_14d=EXCLUDED.rework_lines_14d,
			updated_at=now()
		RETURNING `+prReviewMetricColumns,
		m.ID, m.ProjectID, m.WorkItemID, m.RepositoryName, m.PRNumber, m.PRURL,
		m.AuthorID, m.ReviewerID, m.AIAssisted, m.State, m.OpenedAt, m.MergedAt,
		m.LinesChanged, m.ReworkLines14d)
	return scanPRReviewMetric(row)
}

// ListPRReviewMetrics lists a project's pull request metrics newest first.
func (s *Store) ListPRReviewMetrics(ctx context.Context, projectID string, limit int) ([]PRReviewMetric, error) {
	if limit <= 0 {
		limit = 100
	}
	rows, err := s.pool.Query(ctx, `SELECT `+prReviewMetricColumns+` FROM pr_review_metrics
		WHERE project_id=$1::uuid ORDER BY opened_at DESC, id DESC LIMIT $2`, projectID, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []PRReviewMetric{}
	for rows.Next() {
		m, err := scanPRReviewMetric(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, m)
	}
	return out, rows.Err()
}

// AIGovernanceMetricsSummary holds the AI4Coding baseline metrics and verdict.
type AIGovernanceMetricsSummary struct {
	ProjectID                 string   `json:"project_id"`
	WindowDays                int      `json:"window_days"`
	ReviewLeadTimeMedianHours float64  `json:"review_lead_time_median_hours"`
	ReviewLeadTimeP90Hours    float64  `json:"review_lead_time_p90_hours"`
	MergedPRCount             int      `json:"merged_pr_count"`
	PendingReviewBacklog      int      `json:"pending_review_backlog"`
	ReworkRate14dPct          float64  `json:"rework_rate_14d_pct"`
	TotalLinesChanged         int      `json:"total_lines_changed"`
	TotalReworkLines14d       int      `json:"total_rework_lines_14d"`
	DoDBlockedCount           int      `json:"dod_blocked_count"`
	DoDWaivedCount            int      `json:"dod_waived_count"`
	DoDViolationCount         int      `json:"dod_violation_count"`
	SpecGateBlockedCount      int      `json:"spec_gate_blocked_count"`
	GovernanceActionOccurred  bool     `json:"governance_action_occurred"`
	AlertLevel                string   `json:"alert_level"`
	AlertReasons              []string `json:"alert_reasons"`
}

// aiGovernanceThresholds carries the policy thresholds used for alert levels.
type aiGovernanceThresholds struct {
	PendingWarn int
	PendingCrit int
	ReworkWarn  float64
	ReworkCrit  float64
}

func aiGovernanceDefaultThresholds() aiGovernanceThresholds {
	return aiGovernanceThresholds{PendingWarn: 5, PendingCrit: 10, ReworkWarn: 15, ReworkCrit: 25}
}

func (s *Store) aiGovernanceThresholds(ctx context.Context, projectID string) aiGovernanceThresholds {
	t := aiGovernanceDefaultThresholds()
	var warnPending, critPending int
	var warnRework, critRework float64
	err := s.pool.QueryRow(ctx, `SELECT max_pending_reviews_warn, max_pending_reviews_crit,
		rework_rate_warn_pct, rework_rate_crit_pct FROM project_dod_policies WHERE project_id=$1::uuid`, projectID).
		Scan(&warnPending, &critPending, &warnRework, &critRework)
	if err != nil {
		return t
	}
	if warnPending > 0 {
		t.PendingWarn = warnPending
	}
	if critPending > 0 {
		t.PendingCrit = critPending
	}
	if warnRework > 0 {
		t.ReworkWarn = warnRework
	}
	if critRework > 0 {
		t.ReworkCrit = critRework
	}
	return t
}

func nearestRankPercentile(sorted []float64, pct float64) float64 {
	if len(sorted) == 0 {
		return 0
	}
	rank := int(math.Ceil(pct / 100 * float64(len(sorted))))
	if rank < 1 {
		rank = 1
	}
	if rank > len(sorted) {
		rank = len(sorted)
	}
	return math.Round(sorted[rank-1]*100) / 100
}

func (s *Store) prLeadTimes(ctx context.Context, projectID string, cutoff time.Time) ([]float64, int, error) {
	rows, err := s.pool.Query(ctx, `SELECT extract(epoch FROM (merged_at - opened_at)) / 3600.0
		FROM pr_review_metrics WHERE project_id=$1::uuid AND merged_at IS NOT NULL AND opened_at >= $2`, projectID, cutoff)
	if err != nil {
		return nil, 0, err
	}
	defer rows.Close()
	hours := []float64{}
	for rows.Next() {
		var h float64
		if err := rows.Scan(&h); err != nil {
			return nil, 0, err
		}
		if h < 0 {
			h = 0
		}
		hours = append(hours, h)
	}
	if err := rows.Err(); err != nil {
		return nil, 0, err
	}
	sort.Float64s(hours)
	return hours, len(hours), nil
}

func (s *Store) prReworkTotals(ctx context.Context, projectID string, cutoff time.Time) (int, int, error) {
	var lines, rework int
	err := s.pool.QueryRow(ctx, `SELECT coalesce(sum(lines_changed),0), coalesce(sum(rework_lines_14d),0)
		FROM pr_review_metrics WHERE project_id=$1::uuid AND opened_at >= $2`, projectID, cutoff).Scan(&lines, &rework)
	return lines, rework, err
}

func (s *Store) pendingReviewBacklog(ctx context.Context, projectID string) (int, error) {
	var count int
	err := s.pool.QueryRow(ctx, `SELECT count(*) FROM pr_review_metrics WHERE project_id=$1::uuid AND state='open'`, projectID).Scan(&count)
	return count, err
}

func (s *Store) gateEventCounts(ctx context.Context, projectID string, cutoff time.Time) (blocked, waived, specBlocked int, err error) {
	err = s.pool.QueryRow(ctx, `SELECT
		count(*) FILTER(WHERE gate_type='dod_gate' AND outcome='blocked'),
		count(*) FILTER(WHERE gate_type='dod_gate' AND outcome='waived'),
		count(*) FILTER(WHERE gate_type='spec_gate' AND outcome='blocked')
		FROM dod_gate_events WHERE project_id=$1::uuid AND created_at >= $2`, projectID, cutoff).Scan(&blocked, &waived, &specBlocked)
	return
}

func evaluateAIAlertLevel(summary *AIGovernanceMetricsSummary, t aiGovernanceThresholds) {
	level := "green"
	reasons := []string{}
	if summary.PendingReviewBacklog >= t.PendingCrit {
		level = "red"
		reasons = append(reasons, "pending_review_backlog exceeds critical threshold")
	} else if summary.PendingReviewBacklog >= t.PendingWarn {
		if level == "green" {
			level = "yellow"
		}
		reasons = append(reasons, "pending_review_backlog exceeds warning threshold")
	}
	if summary.ReworkRate14dPct >= t.ReworkCrit {
		level = "red"
		reasons = append(reasons, "rework_rate_14d exceeds critical threshold")
	} else if summary.ReworkRate14dPct >= t.ReworkWarn {
		if level == "green" {
			level = "yellow"
		}
		reasons = append(reasons, "rework_rate_14d exceeds warning threshold")
	}
	summary.AlertLevel = level
	summary.AlertReasons = reasons
}

// GetAIGovernanceMetrics computes the AI4Coding baseline metrics and alert verdict for a project.
func (s *Store) GetAIGovernanceMetrics(ctx context.Context, projectID string, windowDays int) (AIGovernanceMetricsSummary, error) {
	if windowDays <= 0 {
		windowDays = 30
	}
	cutoff := time.Now().AddDate(0, 0, -windowDays)
	summary := AIGovernanceMetricsSummary{ProjectID: projectID, WindowDays: windowDays, AlertReasons: []string{}}
	hours, merged, err := s.prLeadTimes(ctx, projectID, cutoff)
	if err != nil {
		return summary, err
	}
	summary.MergedPRCount = merged
	summary.ReviewLeadTimeMedianHours = nearestRankPercentile(hours, 50)
	summary.ReviewLeadTimeP90Hours = nearestRankPercentile(hours, 90)
	if summary.PendingReviewBacklog, err = s.pendingReviewBacklog(ctx, projectID); err != nil {
		return summary, err
	}
	if summary.TotalLinesChanged, summary.TotalReworkLines14d, err = s.prReworkTotals(ctx, projectID, cutoff); err != nil {
		return summary, err
	}
	if summary.TotalLinesChanged > 0 {
		summary.ReworkRate14dPct = math.Round(float64(summary.TotalReworkLines14d)/float64(summary.TotalLinesChanged)*10000) / 100
	}
	summary.DoDBlockedCount, summary.DoDWaivedCount, summary.SpecGateBlockedCount, err = s.gateEventCounts(ctx, projectID, cutoff)
	if err != nil {
		return summary, err
	}
	summary.DoDViolationCount = summary.DoDBlockedCount + summary.DoDWaivedCount
	summary.GovernanceActionOccurred = (summary.DoDBlockedCount + summary.SpecGateBlockedCount) > 0
	evaluateAIAlertLevel(&summary, s.aiGovernanceThresholds(ctx, projectID))
	return summary, nil
}

// aiGovernanceRiskSpec describes one risk alert produced from governance metrics.
type aiGovernanceRiskSpec struct {
	RiskType string
	Severity string
	Title    string
	Detail   string
	Action   string
}

func aiGovernanceRiskSpecs(m AIGovernanceMetricsSummary, t aiGovernanceThresholds) []aiGovernanceRiskSpec {
	specs := []aiGovernanceRiskSpec{}
	if m.PendingReviewBacklog >= t.PendingWarn {
		severity := "medium"
		if m.AlertLevel == "red" {
			severity = "high"
		}
		specs = append(specs, aiGovernanceRiskSpec{
			RiskType: "ai_governance_review_backlog",
			Severity: severity,
			Title:    "AI governance: pending review backlog",
			Detail:   "待评审 PR 积压超过阈值，需要加快人工评审吞吐。",
			Action:   "增加独立评审人并优先清理待评审队列。",
		})
	}
	if m.ReworkRate14dPct >= t.ReworkWarn {
		severity := "medium"
		if m.AlertLevel == "red" {
			severity = "high"
		}
		specs = append(specs, aiGovernanceRiskSpec{
			RiskType: "ai_governance_rework_rate",
			Severity: severity,
			Title:    "AI governance: rework rate above threshold",
			Detail:   "14 天返工行占比超过阈值，AI 辅助 PR 质量需要收紧。",
			Action:   "加强规格门禁与 DoD 校验，回查高返工仓库。",
		})
	}
	return specs
}

func (s *Store) upsertGovernanceRisk(ctx context.Context, tx pgx.Tx, projectID string, m AIGovernanceMetricsSummary) ([]map[string]any, error) {
	specs := aiGovernanceRiskSpecs(m, s.aiGovernanceThresholds(ctx, projectID))
	evidence, _ := json.Marshal(map[string]any{
		"window_days": m.WindowDays, "alert_level": m.AlertLevel,
		"alert_reasons": m.AlertReasons, "pending_review_backlog": m.PendingReviewBacklog,
		"rework_rate_14d_pct": m.ReworkRate14dPct,
	})
	out := []map[string]any{}
	for _, spec := range specs {
		row := tx.QueryRow(ctx, `WITH updated AS (
			UPDATE risk_alerts SET severity=$3, title=$4, description=$5, evidence=$6,
				suggested_action=$7, updated_at=now()
			WHERE project_id=$1::uuid AND risk_type=$2 AND status='active'
			RETURNING row_to_json(risk_alerts) AS doc
		), inserted AS (
			INSERT INTO risk_alerts (id, project_id, risk_type, severity, title, description, evidence, suggested_action, status)
			SELECT gen_random_uuid(), $1::uuid, $2, $3, $4, $5, $6, $7, 'active'
			WHERE NOT EXISTS (SELECT 1 FROM updated)
			RETURNING row_to_json(risk_alerts) AS doc
		)
		SELECT doc FROM updated UNION ALL SELECT doc FROM inserted`,
			projectID, spec.RiskType, spec.Severity, spec.Title, spec.Detail, string(evidence), spec.Action)
		var raw json.RawMessage
		if err := row.Scan(&raw); err != nil {
			if errors.Is(err, pgx.ErrNoRows) {
				continue
			}
			return nil, err
		}
		var doc map[string]any
		if err := json.Unmarshal(raw, &doc); err != nil {
			return nil, err
		}
		out = append(out, doc)
	}
	return out, nil
}

// SyncAIGovernanceRiskAlerts refreshes risk_alerts rows for yellow or red governance verdicts.
func (s *Store) SyncAIGovernanceRiskAlerts(ctx context.Context, projectID string, windowDays int) ([]map[string]any, error) {
	metrics, err := s.GetAIGovernanceMetrics(ctx, projectID, windowDays)
	if err != nil {
		return nil, err
	}
	if metrics.AlertLevel != "yellow" && metrics.AlertLevel != "red" {
		return []map[string]any{}, nil
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	alerts, err := s.upsertGovernanceRisk(ctx, tx, projectID, metrics)
	if err != nil {
		return nil, err
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, err
	}
	return alerts, nil
}

// PilotReport aggregates the 30-day AI governance pilot metrics, the E25
// FinOps cost / labour / rework / benefit segment and the recommendation.
type PilotReport struct {
	GeneratedAt      time.Time                  `json:"generated_at"`
	ProjectID        string                     `json:"project_id"`
	WindowDays       int                        `json:"window_days"`
	Metrics          AIGovernanceMetricsSummary `json:"metrics"`
	FinOps           *ProjectAIFinOpsReport     `json:"finops,omitempty"`
	RecentGateEvents []map[string]any           `json:"recent_gate_events"`
	Recommendation   string                     `json:"recommendation"`
}

func aiGovernanceRecommendation(level string) string {
	switch level {
	case "red":
		return "暂停扩面：先整改红灯预警项并重新评估试点。"
	case "yellow":
		return "谨慎推进：清理预警项后再扩大试点范围。"
	default:
		return "继续推进试点并考虑规模化推广。"
	}
}

func (s *Store) recentGateEventDocs(ctx context.Context, projectID string, limit int) ([]map[string]any, error) {
	rows, err := s.pool.Query(ctx, `SELECT row_to_json(e) FROM dod_gate_events e
		WHERE project_id=$1::uuid ORDER BY created_at DESC, id DESC LIMIT $2`, projectID, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []map[string]any{}
	for rows.Next() {
		var raw json.RawMessage
		if err := rows.Scan(&raw); err != nil {
			return nil, err
		}
		var doc map[string]any
		if err := json.Unmarshal(raw, &doc); err != nil {
			return nil, err
		}
		out = append(out, doc)
	}
	return out, rows.Err()
}

// BuildAIGovernancePilotReport builds the 30-day pilot report with metrics,
// gate events and recommendation. The financial segment is attached only when
// the caller holds the explicit ai_finops view grant; governance metrics stay
// available to plain project viewers.
func (s *Store) BuildAIGovernancePilotReport(ctx context.Context, p authz.Principal, projectID string, windowDays int) (PilotReport, error) {
	if err := s.ensureOrgProject(ctx, p, projectID); err != nil {
		return PilotReport{}, err
	}
	if windowDays <= 0 {
		windowDays = 30
	}
	metrics, err := s.GetAIGovernanceMetrics(ctx, projectID, windowDays)
	if err != nil {
		return PilotReport{}, err
	}
	events, err := s.recentGateEventDocs(ctx, projectID, 50)
	if err != nil {
		return PilotReport{}, err
	}
	var finops *ProjectAIFinOpsReport
	canView, err := s.CanViewAIFinOps(ctx, p, projectID)
	if err != nil {
		return PilotReport{}, err
	}
	if canView {
		report, err := s.GetProjectAIFinOpsReport(ctx, p, projectID, windowDays)
		if err != nil {
			return PilotReport{}, err
		}
		finops = &report
	}
	return PilotReport{
		GeneratedAt:      time.Now(),
		ProjectID:        projectID,
		WindowDays:       windowDays,
		Metrics:          metrics,
		FinOps:           finops,
		RecentGateEvents: events,
		Recommendation:   aiGovernanceRecommendation(metrics.AlertLevel),
	}, nil
}
