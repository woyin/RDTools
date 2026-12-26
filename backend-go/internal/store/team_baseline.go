package store

import (
	"context"
	"fmt"
	"math"
	"sort"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

const (
	teamBaselineDefaultDays   = 30
	teamBaselineMaxDays       = 365
	teamBaselineMinSampleSize = 5
	teamBaselineMaturityDays  = 14
)

// TeamBaselineWindow describes one half-open UTC comparison window.
type TeamBaselineWindow struct {
	Start    time.Time `json:"start"`
	End      time.Time `json:"end"`
	Complete bool      `json:"complete"`
}

// TeamBaselineWindows holds the equal-length baseline and pilot windows.
type TeamBaselineWindows struct {
	Baseline TeamBaselineWindow `json:"baseline"`
	Pilot    TeamBaselineWindow `json:"pilot"`
}

// TeamBaselineDistribution is a nullable cycle-time percentile summary.
type TeamBaselineDistribution struct {
	Median     *float64 `json:"median"`
	P90        *float64 `json:"p90"`
	SampleSize int      `json:"sample_size"`
}

// TeamBaselineMetrics is one team/complexity window observation. Missing
// denominators are represented as JSON null, never as fabricated zeroes.
type TeamBaselineMetrics struct {
	PRSampleSize             int                       `json:"pr_sample_size"`
	MergedPRSampleSize       int                       `json:"merged_pr_sample_size"`
	LinkedWorkItemCount      int                       `json:"linked_work_item_count"`
	CycleTimeHours           *TeamBaselineDistribution `json:"cycle_time_hours"`
	ReworkRatePct            *float64                  `json:"rework_rate_pct"`
	ReworkNumerator          int                       `json:"rework_numerator"`
	ReworkDenominator        int                       `json:"rework_denominator"`
	ReworkMatureSampleSize   int                       `json:"rework_mature_sample_size"`
	ImmatureReworkSampleSize int                       `json:"immature_rework_sample_size"`
	QualityCleanPRRatePct    *float64                  `json:"quality_clean_pr_rate_pct"`
	QualityCleanPRCount      int                       `json:"quality_clean_pr_count"`
	QualityDenominator       int                       `json:"quality_denominator"`
	AIAdoptionRatePct        *float64                  `json:"ai_adoption_rate_pct"`
	AIAssistedPRCount        int                       `json:"ai_assisted_pr_count"`
	AIAdoptionSampleSize     int                       `json:"ai_adoption_sample_size"`
}

// TeamBaselineComparison holds pilot-minus-baseline deltas. A delta is null
// whenever either side has no denominator.
type TeamBaselineComparison struct {
	CycleTimeMedianHoursDelta  *float64 `json:"cycle_time_median_hours_delta"`
	CycleTimeP90HoursDelta     *float64 `json:"cycle_time_p90_hours_delta"`
	ReworkRatePctDelta         *float64 `json:"rework_rate_pct_delta"`
	QualityCleanPRRatePctDelta *float64 `json:"quality_clean_pr_rate_pct_delta"`
	AIAdoptionRatePctDelta     *float64 `json:"ai_adoption_rate_pct_delta"`
	PRSampleSizeDelta          int      `json:"pr_sample_size_delta"`
	Interpretation             string   `json:"interpretation"`
}

// TeamBaselineStratum compares one story-point complexity band over both
// windows. Unestimated work is always emitted as its own stratum.
type TeamBaselineStratum struct {
	Complexity string                 `json:"complexity"`
	Estimated  bool                   `json:"estimated"`
	Baseline   TeamBaselineMetrics    `json:"baseline"`
	Pilot      TeamBaselineMetrics    `json:"pilot"`
	Comparison TeamBaselineComparison `json:"comparison"`
	Warnings   []string               `json:"warnings"`
}

// TeamBaselineTeam groups complexity strata for one team.
type TeamBaselineTeam struct {
	TeamID     *string               `json:"team_id"`
	TeamKey    string                `json:"team_key"`
	TeamName   string                `json:"team_name"`
	Unassigned bool                  `json:"unassigned"`
	Strata     []TeamBaselineStratum `json:"strata"`
}

// TeamBaselineMethodology documents scope, denominators and limitations.
type TeamBaselineMethodology struct {
	Windows      string            `json:"windows"`
	SampleScope  string            `json:"sample_scope"`
	Complexity   map[string]string `json:"complexity_bands"`
	Denominators map[string]string `json:"denominators"`
	Maturity     string            `json:"rework_maturity"`
	SmallSample  string            `json:"small_sample"`
	MissingData  string            `json:"missing_data"`
	Visibility   string            `json:"visibility"`
	Caveat       string            `json:"caveat"`
}

// TeamBaselineReport is the GET team-baseline response.
type TeamBaselineReport struct {
	ProjectID            string                  `json:"project_id"`
	PilotDate            string                  `json:"pilot_date"`
	Days                 int                     `json:"days"`
	GeneratedAt          time.Time               `json:"generated_at"`
	EvidenceType         string                  `json:"evidence_type"`
	CausalClaimAllowed   bool                    `json:"causal_claim_allowed"`
	Windows              TeamBaselineWindows     `json:"windows"`
	WindowComplete       bool                    `json:"window_complete"`
	IncompleteWindows    []string                `json:"incomplete_windows"`
	VisibilityComplete   bool                    `json:"visibility_complete"`
	SmallSampleThreshold int                     `json:"small_sample_threshold"`
	Warnings             []string                `json:"warnings"`
	Methodology          TeamBaselineMethodology `json:"methodology"`
	Teams                []TeamBaselineTeam      `json:"teams"`
}

type teamBaselinePR struct {
	ID          string
	AIAssisted  bool
	OpenedAt    time.Time
	MergedAt    *time.Time
	Lines       int
	Rework      int
	WorkItemID  string
	TeamID      *string
	TeamKey     string
	TeamName    string
	StoryPoints *float64
}

type teamBaselineBucket struct {
	prs        int
	merged     int
	ai         int
	workItems  map[string]struct{}
	cycles     []float64
	reworkNum  int
	reworkDen  int
	mature     int
	immature   int
	clean      int
	qualityDen int
}

type teamBaselineStratumAccum struct {
	baseline teamBaselineBucket
	pilot    teamBaselineBucket
}

type teamBaselineTeamAccum struct {
	id     *string
	key    string
	name   string
	strata map[string]*teamBaselineStratumAccum
}

func teamBaselineComplexity(points *float64) string {
	if points == nil || *points <= 0 {
		return "unestimated"
	}
	switch {
	case *points <= 2:
		return "small"
	case *points <= 5:
		return "medium"
	default:
		return "large"
	}
}

func teamBaselinePct(numerator, denominator int) *float64 {
	if denominator <= 0 {
		return nil
	}
	value := math.Round(float64(numerator)/float64(denominator)*10000) / 100
	return &value
}

func teamBaselineDelta(pilot, baseline *float64) *float64 {
	if pilot == nil || baseline == nil {
		return nil
	}
	value := math.Round((*pilot-*baseline)*100) / 100
	return &value
}

func teamBaselineNewBucket() teamBaselineBucket {
	return teamBaselineBucket{workItems: map[string]struct{}{}}
}

func teamBaselineAddPR(bucket *teamBaselineBucket, row teamBaselinePR, asOf time.Time) {
	bucket.prs++
	if row.AIAssisted {
		bucket.ai++
	}
	bucket.workItems[row.WorkItemID] = struct{}{}
	if row.MergedAt == nil || row.MergedAt.Before(row.OpenedAt) {
		return
	}
	bucket.merged++
	hours := row.MergedAt.Sub(row.OpenedAt).Hours()
	if hours < 0 {
		hours = 0
	}
	bucket.cycles = append(bucket.cycles, hours)
	mature := !row.MergedAt.Add(teamBaselineMaturityDays * 24 * time.Hour).After(asOf)
	if row.Lines > 0 {
		if mature {
			bucket.mature++
			bucket.reworkNum += row.Rework
			bucket.reworkDen += row.Lines
		} else {
			bucket.immature++
		}
	}
	if mature {
		bucket.qualityDen++
		if row.Rework == 0 {
			bucket.clean++
		}
	}
}

func teamBaselineMedian(sorted []float64) float64 {
	middle := len(sorted) / 2
	if len(sorted)%2 == 1 {
		return math.Round(sorted[middle]*100) / 100
	}
	return math.Round((sorted[middle-1]+sorted[middle])/2*100) / 100
}

func teamBaselineDistribution(samples []float64) *TeamBaselineDistribution {
	if len(samples) == 0 {
		return nil
	}
	sort.Float64s(samples)
	median := teamBaselineMedian(samples)
	p90 := nearestRankPercentile(samples, 90)
	return &TeamBaselineDistribution{Median: &median, P90: &p90, SampleSize: len(samples)}
}

func teamBaselineMetrics(bucket teamBaselineBucket) TeamBaselineMetrics {
	return TeamBaselineMetrics{
		PRSampleSize:             bucket.prs,
		MergedPRSampleSize:       bucket.merged,
		LinkedWorkItemCount:      len(bucket.workItems),
		CycleTimeHours:           teamBaselineDistribution(bucket.cycles),
		ReworkRatePct:            teamBaselinePct(bucket.reworkNum, bucket.reworkDen),
		ReworkNumerator:          bucket.reworkNum,
		ReworkDenominator:        bucket.reworkDen,
		ReworkMatureSampleSize:   bucket.mature,
		ImmatureReworkSampleSize: bucket.immature,
		QualityCleanPRRatePct:    teamBaselinePct(bucket.clean, bucket.qualityDen),
		QualityCleanPRCount:      bucket.clean,
		QualityDenominator:       bucket.qualityDen,
		AIAdoptionRatePct:        teamBaselinePct(bucket.ai, bucket.prs),
		AIAssistedPRCount:        bucket.ai,
		AIAdoptionSampleSize:     bucket.prs,
	}
}

func teamBaselineComparison(baseline, pilot TeamBaselineMetrics) TeamBaselineComparison {
	out := TeamBaselineComparison{
		PRSampleSizeDelta:          pilot.PRSampleSize - baseline.PRSampleSize,
		Interpretation:             "observational_association_not_causation",
		ReworkRatePctDelta:         teamBaselineDelta(pilot.ReworkRatePct, baseline.ReworkRatePct),
		QualityCleanPRRatePctDelta: teamBaselineDelta(pilot.QualityCleanPRRatePct, baseline.QualityCleanPRRatePct),
		AIAdoptionRatePctDelta:     teamBaselineDelta(pilot.AIAdoptionRatePct, baseline.AIAdoptionRatePct),
	}
	if baseline.CycleTimeHours != nil && pilot.CycleTimeHours != nil {
		out.CycleTimeMedianHoursDelta = teamBaselineDelta(pilot.CycleTimeHours.Median, baseline.CycleTimeHours.Median)
		out.CycleTimeP90HoursDelta = teamBaselineDelta(pilot.CycleTimeHours.P90, baseline.CycleTimeHours.P90)
	}
	return out
}

func teamBaselineWindowWarnings(window, teamKey, complexity string, metrics TeamBaselineMetrics) []string {
	if metrics.PRSampleSize >= teamBaselineMinSampleSize {
		return nil
	}
	message := fmt.Sprintf("small_sample:%s:team=%s:complexity=%s:pr_sample_size=%d<min=%d",
		window, teamKey, complexity, metrics.PRSampleSize, teamBaselineMinSampleSize)
	return []string{message}
}

func teamBaselineStratumWarnings(teamKey, complexity string, baseline, pilot TeamBaselineMetrics) []string {
	out := []string{}
	out = append(out, teamBaselineWindowWarnings("baseline", teamKey, complexity, baseline)...)
	out = append(out, teamBaselineWindowWarnings("pilot", teamKey, complexity, pilot)...)
	return out
}

func teamBaselineAccumTeam(acc map[string]*teamBaselineTeamAccum, row teamBaselinePR) *teamBaselineTeamAccum {
	key := "__unassigned__"
	if row.TeamID != nil {
		key = *row.TeamID
	}
	if existing := acc[key]; existing != nil {
		return existing
	}
	team := &teamBaselineTeamAccum{id: row.TeamID, key: row.TeamKey, name: row.TeamName,
		strata: map[string]*teamBaselineStratumAccum{}}
	if team.id == nil {
		team.key = "unassigned"
		team.name = "未分配团队"
	}
	if team.key == "" {
		team.key = "team"
	}
	if team.name == "" {
		team.name = team.key
	}
	acc[key] = team
	return team
}

func aggregateTeamBaseline(rows []teamBaselinePR, asOf, pilotStart time.Time) map[string]*teamBaselineTeamAccum {
	acc := map[string]*teamBaselineTeamAccum{}
	for _, row := range rows {
		team := teamBaselineAccumTeam(acc, row)
		complexity := teamBaselineComplexity(row.StoryPoints)
		stratum := team.strata[complexity]
		if stratum == nil {
			stratum = &teamBaselineStratumAccum{baseline: teamBaselineNewBucket(), pilot: teamBaselineNewBucket()}
			team.strata[complexity] = stratum
		}
		if row.OpenedAt.Before(pilotStart) {
			teamBaselineAddPR(&stratum.baseline, row, asOf)
		} else {
			teamBaselineAddPR(&stratum.pilot, row, asOf)
		}
	}
	return acc
}

func teamBaselineTeamKeys(acc map[string]*teamBaselineTeamAccum) []string {
	keys := make([]string, 0, len(acc))
	for key := range acc {
		keys = append(keys, key)
	}
	sort.Slice(keys, func(i, j int) bool {
		left, right := acc[keys[i]], acc[keys[j]]
		if left.key != right.key {
			return left.key < right.key
		}
		return keys[i] < keys[j]
	})
	return keys
}

func buildTeamBaselineTeams(rows []teamBaselinePR, asOf, pilotStart time.Time, report *TeamBaselineReport) []TeamBaselineTeam {
	acc := aggregateTeamBaseline(rows, asOf, pilotStart)
	teams := []TeamBaselineTeam{}
	order := []string{"small", "medium", "large", "unestimated"}
	for _, key := range teamBaselineTeamKeys(acc) {
		teamAcc := acc[key]
		team := TeamBaselineTeam{TeamID: teamAcc.id, TeamKey: teamAcc.key, TeamName: teamAcc.name,
			Unassigned: teamAcc.id == nil, Strata: []TeamBaselineStratum{}}
		for _, complexity := range order {
			stratumAcc := teamAcc.strata[complexity]
			if stratumAcc == nil {
				continue
			}
			baseline := teamBaselineMetrics(stratumAcc.baseline)
			pilot := teamBaselineMetrics(stratumAcc.pilot)
			warnings := teamBaselineStratumWarnings(teamAcc.key, complexity, baseline, pilot)
			team.Strata = append(team.Strata, TeamBaselineStratum{
				Complexity: complexity,
				Estimated:  complexity != "unestimated",
				Baseline:   baseline,
				Pilot:      pilot,
				Comparison: teamBaselineComparison(baseline, pilot),
				Warnings:   warnings,
			})
			report.Warnings = append(report.Warnings, warnings...)
		}
		teams = append(teams, team)
	}
	return teams
}

func (s *Store) loadTeamBaselinePRs(ctx context.Context, p authz.Principal, projectID string, start, end time.Time) ([]teamBaselinePR, error) {
	args := []any{projectID, start, end}
	visibility := ""
	if !p.IsAdmin {
		args = append(args, p.UserID)
		visibility = " AND " + authz.VisibilityClause(fmt.Sprintf("$%d", len(args)))
	}
	query := `SELECT pr.id::text, pr.ai_assisted, pr.opened_at, pr.merged_at,
		pr.lines_changed, pr.rework_lines_14d, w.id::text,
		w.team_id::text, COALESCE(t.key,''), COALESCE(t.name,''), w.story_points
		FROM pr_review_metrics pr
		JOIN work_items w ON w.id = pr.work_item_id AND w.project_id = pr.project_id
		LEFT JOIN teams t ON t.id = w.team_id
		WHERE pr.project_id = $1::uuid AND w.project_id = $1::uuid
		  AND pr.opened_at >= $2 AND pr.opened_at < $3` + visibility + `
		ORDER BY pr.opened_at, pr.id`
	rows, err := s.pool.Query(ctx, query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []teamBaselinePR{}
	for rows.Next() {
		var row teamBaselinePR
		if err := rows.Scan(&row.ID, &row.AIAssisted, &row.OpenedAt, &row.MergedAt,
			&row.Lines, &row.Rework, &row.WorkItemID, &row.TeamID,
			&row.TeamKey, &row.TeamName, &row.StoryPoints); err != nil {
			return nil, err
		}
		out = append(out, row)
	}
	return out, rows.Err()
}

func (s *Store) teamBaselineVisibilityComplete(ctx context.Context, p authz.Principal, projectID string) (bool, error) {
	if p.IsAdmin {
		return true, nil
	}
	var total, visible int
	query := `SELECT count(*), count(*) FILTER (WHERE ` + authz.VisibilityClause("$2") + `)
		FROM work_items w WHERE w.project_id = $1::uuid`
	if err := s.pool.QueryRow(ctx, query, projectID, p.UserID).Scan(&total, &visible); err != nil {
		return false, err
	}
	return total == visible, nil
}

func teamBaselineMethodology() TeamBaselineMethodology {
	return TeamBaselineMethodology{
		Windows:     "UTC half-open windows of equal length days: baseline=[pilot_date-days, pilot_date), pilot=[pilot_date, pilot_date+days). Each window reports whether its end has been reached as of generated_at.",
		SampleScope: "Only pull requests whose opened_at falls in the window, whose project_id is the requested project, and whose linked work item is a project-visible work item in the same project. Cross-project and hidden items are excluded.",
		Complexity: map[string]string{
			"small":       "story_points > 0 and <= 2",
			"medium":      "story_points > 2 and <= 5",
			"large":       "story_points > 5",
			"unestimated": "story_points is null or <= 0; always emitted separately",
		},
		Denominators: map[string]string{
			"cycle_time_hours":          "Merged PRs with merged_at >= opened_at; median and p90 over merged_at-opened_at.",
			"rework_rate_pct":           "sum(rework_lines_14d) / sum(lines_changed) over mature merged PRs with lines_changed > 0; immature samples are reported separately and excluded.",
			"quality_clean_pr_rate_pct": "Mature merged PRs with rework_lines_14d = 0 / mature merged PRs.",
			"ai_adoption_rate_pct":      "PRs with ai_assisted=true / all PRs in the window stratum.",
		},
		Maturity:    "A merged PR's 14-day rework observation is mature only when merged_at + 14 days <= generated_at. Immature merged PRs with lines_changed > 0 are counted in immature_rework_sample_size and excluded from rework and quality denominators.",
		SmallSample: fmt.Sprintf("Any window stratum with pr_sample_size < %d emits a small_sample warning; metrics still report observed values with sample sizes.", teamBaselineMinSampleSize),
		MissingData: "A metric with no denominator is JSON null; missing values are never coerced to zero.",
		Visibility:  "Non-admin callers are restricted to items allowed by the shared visibility rule; visibility_complete=false discloses when project items were hidden.",
		Caveat:      "This is an observational before/after association, not a randomized or causal estimate. Do not extrapolate differences as the causal effect of AI adoption or team interventions.",
	}
}

// TeamBaseline builds the E14 team/complexity stratified pilot baseline
// comparison. It is read-only, scoped to one project and applies the caller's
// work-item visibility rule for non-admin principals.
func (s *Store) TeamBaseline(ctx context.Context, p authz.Principal, projectID string, pilotDate time.Time, days int) (TeamBaselineReport, error) {
	if days < 1 || days > teamBaselineMaxDays {
		return TeamBaselineReport{}, RuleError{Status: 422, Detail: fmt.Sprintf("days must be between 1 and %d", teamBaselineMaxDays)}
	}
	if pilotDate.IsZero() {
		return TeamBaselineReport{}, RuleError{Status: 422, Detail: "pilot_date is required"}
	}
	asOf := time.Now().UTC()
	pilotStart := time.Date(pilotDate.Year(), pilotDate.Month(), pilotDate.Day(), 0, 0, 0, 0, time.UTC)
	duration := time.Duration(days) * 24 * time.Hour
	baselineStart := pilotStart.Add(-duration)
	pilotEnd := pilotStart.Add(duration)
	report := TeamBaselineReport{
		ProjectID:          projectID,
		PilotDate:          pilotStart.Format(time.DateOnly),
		Days:               days,
		GeneratedAt:        asOf,
		EvidenceType:       "observational",
		CausalClaimAllowed: false,
		Windows: TeamBaselineWindows{
			Baseline: TeamBaselineWindow{Start: baselineStart, End: pilotStart, Complete: !pilotStart.After(asOf)},
			Pilot:    TeamBaselineWindow{Start: pilotStart, End: pilotEnd, Complete: !pilotEnd.After(asOf)},
		},
		IncompleteWindows:    []string{},
		SmallSampleThreshold: teamBaselineMinSampleSize,
		Warnings:             []string{},
		Methodology:          teamBaselineMethodology(),
		Teams:                []TeamBaselineTeam{},
	}
	if !report.Windows.Baseline.Complete {
		report.IncompleteWindows = append(report.IncompleteWindows, "baseline")
		report.Warnings = append(report.Warnings, "incomplete_window:baseline")
	}
	if !report.Windows.Pilot.Complete {
		report.IncompleteWindows = append(report.IncompleteWindows, "pilot")
		report.Warnings = append(report.Warnings, "incomplete_window:pilot")
	}
	report.WindowComplete = len(report.IncompleteWindows) == 0
	visibilityComplete, err := s.teamBaselineVisibilityComplete(ctx, p, projectID)
	if err != nil {
		return report, err
	}
	report.VisibilityComplete = visibilityComplete
	if !visibilityComplete {
		report.Warnings = append(report.Warnings, "incomplete_visibility:hidden_work_items_excluded")
	}
	rows, err := s.loadTeamBaselinePRs(ctx, p, projectID, baselineStart, pilotEnd)
	if err != nil {
		return report, err
	}
	report.Teams = buildTeamBaselineTeams(rows, asOf, pilotStart, &report)
	return report, nil
}
