package store

import (
	"context"
	"math"
	"time"
)

// CodingImpactDistribution is a non-nullable percentile summary for one cohort.
// The enclosing field is nil when the cohort has no valid samples.
type CodingImpactDistribution struct {
	Median     *float64 `json:"median"`
	P90        *float64 `json:"p90"`
	SampleSize int      `json:"sample_size"`
}

// CodingImpactCohort holds all observed metrics for one sample cohort. A nil
// metric means the cohort has no denominator/data for that metric; it is never
// rendered as a fabricated zero.
type CodingImpactCohort struct {
	Cohort string `json:"cohort"`

	PRSampleSize       int                       `json:"pr_sample_size"`
	MergedPRSampleSize int                       `json:"merged_pr_sample_size"`
	CycleTimeHours     *CodingImpactDistribution `json:"cycle_time_hours"`

	ReworkRatePct     *float64 `json:"rework_rate_pct"`
	ReworkNumerator   int      `json:"rework_numerator"`
	ReworkDenominator int      `json:"rework_denominator"`

	QualityCleanPRRatePct *float64 `json:"quality_clean_pr_rate_pct"`
	QualityCleanPRCount   int      `json:"quality_clean_pr_count"`
	QualityDenominator    int      `json:"quality_denominator"`

	WorkItemSampleSize     int                       `json:"work_item_sample_size"`
	WorkItemDoneSampleSize int                       `json:"work_item_done_sample_size"`
	WorkItemCycleTimeHours *CodingImpactDistribution `json:"work_item_cycle_time_hours"`

	AICostUSD          *float64 `json:"ai_cost_usd"`
	AICostSampleCount  int      `json:"ai_cost_sample_count"`
	AICostMissingCount int      `json:"ai_cost_missing_count"`
}

// CodingImpactCohorts exposes the two comparable cohorts side by side.
type CodingImpactCohorts struct {
	AIAssisted CodingImpactCohort `json:"ai_assisted"`
	NonAI      CodingImpactCohort `json:"non_ai"`
}

// CodingImpactMethodology documents classification, denominators, missing-data
// handling and the observational nature of the comparison.
type CodingImpactMethodology struct {
	SampleClassification map[string]string `json:"sample_classification"`
	Denominators         map[string]string `json:"denominators"`
	MissingData          string            `json:"missing_data"`
	Caveat               string            `json:"caveat"`
}

// CodingImpactComparison contains simple differences (AI minus non-AI). A
// delta is nil whenever either side is nil.
type CodingImpactComparison struct {
	CycleTimeMedianHoursDelta     *float64 `json:"cycle_time_median_hours_delta"`
	ReworkRatePctDelta            *float64 `json:"rework_rate_pct_delta"`
	QualityCleanPRRatePctDelta    *float64 `json:"quality_clean_pr_rate_pct_delta"`
	WorkItemCycleMedianHoursDelta *float64 `json:"work_item_cycle_median_hours_delta"`
	AICostUSDDelta                *float64 `json:"ai_cost_usd_delta"`
	Interpretation                string   `json:"interpretation"`
}

// CodingImpactReport is the GET /coding-impact response.
type CodingImpactReport struct {
	ProjectID          string                  `json:"project_id"`
	WindowDays         int                     `json:"window_days"`
	GeneratedAt        time.Time               `json:"generated_at"`
	EvidenceType       string                  `json:"evidence_type"`
	CausalClaimAllowed bool                    `json:"causal_claim_allowed"`
	Methodology        CodingImpactMethodology `json:"methodology"`
	Cohorts            CodingImpactCohorts     `json:"cohorts"`
	Comparison         CodingImpactComparison  `json:"comparison"`

	UnattributedAICostUSD          *float64 `json:"unattributed_ai_cost_usd"`
	UnattributedAICostSampleCount  int      `json:"unattributed_ai_cost_sample_count"`
	UnattributedAICostMissingCount int      `json:"unattributed_ai_cost_missing_count"`
}

type codingImpactPRRow struct {
	AIAssisted         bool
	PRSampleSize       int
	MergedPRSampleSize int
	CycleSamples       int
	CycleMedian        *float64
	CycleP90           *float64
	ReworkNumerator    int64
	ReworkDenominator  int64
	ReworkPRSamples    int
	CleanPRs           int
}

type codingImpactWorkItemRow struct {
	Cohort       string
	Total        int
	Done         int
	CycleSamples int
	CycleMedian  *float64
	CycleP90     *float64
}

type codingImpactCostRow struct {
	Cohort  string
	Total   int
	Priced  int
	CostUSD *float64
}

func roundCodingImpact(value float64, places int) float64 {
	scale := math.Pow10(places)
	return math.Round(value*scale) / scale
}

func codingImpactPct(numerator, denominator int64) *float64 {
	if denominator <= 0 {
		return nil
	}
	value := roundCodingImpact(float64(numerator)/float64(denominator)*100, 2)
	return &value
}

func codingImpactDistribution(samples int, median, p90 *float64) *CodingImpactDistribution {
	if samples <= 0 || median == nil || p90 == nil {
		return nil
	}
	return &CodingImpactDistribution{
		Median:     median,
		P90:        p90,
		SampleSize: samples,
	}
}

func codingImpactDelta(ai, nonAI *float64, places int) *float64 {
	if ai == nil || nonAI == nil {
		return nil
	}
	value := roundCodingImpact(*ai-*nonAI, places)
	return &value
}

// GetCodingImpact compares observed delivery metrics for AI-assisted and
// non-AI samples in one project. It performs a fixed, small set of read-only
// aggregate queries and never creates or mutates data.
func (s *Store) GetCodingImpact(ctx context.Context, projectID string, days int) (CodingImpactReport, error) {
	if days <= 0 {
		days = 30
	}
	now := time.Now().UTC()
	cutoff := now.Add(-time.Duration(days) * 24 * time.Hour)

	report := CodingImpactReport{
		ProjectID:          projectID,
		WindowDays:         days,
		GeneratedAt:        now,
		EvidenceType:       "observational",
		CausalClaimAllowed: false,
		Methodology: CodingImpactMethodology{
			SampleClassification: map[string]string{
				"pr_cohort":        "pr_review_metrics.ai_assisted=true is ai_assisted; false is non_ai. Rows are restricted to this project and opened_at >= window cutoff.",
				"work_item_cohort": "A work item is ai_assisted when its spec gate ai_involvement is not 'none' or it has an ai_assisted PR; all other project work items are non_ai.",
				"cost_cohort":      "ai_usage_records are attributed through work_item_id using the work_item_cohort rule. Records without a work item in this project are reported separately as unattributed and excluded from cohort cost.",
			},
			Denominators: map[string]string{
				"cycle_time_hours":           "Merged PRs in the cohort with merged_at >= opened_at; median and nearest-rank-equivalent p90 via percentile_cont over merged_at-opened_at.",
				"rework_rate_pct":            "sum(rework_lines_14d) / sum(lines_changed) over merged PRs with lines_changed > 0.",
				"quality_clean_pr_rate_pct":  "Merged PRs with rework_lines_14d = 0 / all merged PRs in the cohort.",
				"work_item_cycle_time_hours": "Done work items (workflow_statuses.category='done', fallback status done/closed) with created_at in the window and updated_at >= created_at.",
				"ai_cost_usd":                "sum(cost_usd) over attributed ai_usage_records in the window when every record has a cost; otherwise null.",
			},
			MissingData: "Any metric with no denominator or incomplete cost data is returned as JSON null; no missing value is coerced to zero.",
			Caveat:      "This is an observational association between self-selected cohorts, not a randomized or causal estimate. Differences must not be interpreted as the causal effect of AI adoption.",
		},
		Comparison: CodingImpactComparison{
			Interpretation: "observational_association_not_causation",
		},
	}
	report.Cohorts.AIAssisted.Cohort = "ai_assisted"
	report.Cohorts.NonAI.Cohort = "non_ai"

	// 1. PR-level cycle time, rework rate and clean-PR quality by ai_assisted.
	prRows, err := s.pool.Query(ctx, `
		SELECT ai_assisted,
		       count(*)::int,
		       count(*) FILTER (WHERE merged_at IS NOT NULL)::int,
		       count(*) FILTER (WHERE merged_at IS NOT NULL AND merged_at >= opened_at)::int,
		       percentile_cont(0.5) WITHIN GROUP (ORDER BY CASE WHEN merged_at IS NOT NULL AND merged_at >= opened_at THEN extract(epoch FROM (merged_at - opened_at))/3600.0 END),
		       percentile_cont(0.9) WITHIN GROUP (ORDER BY CASE WHEN merged_at IS NOT NULL AND merged_at >= opened_at THEN extract(epoch FROM (merged_at - opened_at))/3600.0 END),
		       COALESCE(sum(rework_lines_14d) FILTER (WHERE merged_at IS NOT NULL AND lines_changed > 0), 0)::bigint,
		       COALESCE(sum(lines_changed) FILTER (WHERE merged_at IS NOT NULL AND lines_changed > 0), 0)::bigint,
		       count(*) FILTER (WHERE merged_at IS NOT NULL AND lines_changed > 0)::int,
		       count(*) FILTER (WHERE merged_at IS NOT NULL AND rework_lines_14d = 0)::int
		FROM pr_review_metrics
		WHERE project_id = $1::uuid AND opened_at >= $2
		GROUP BY ai_assisted`, projectID, cutoff)
	if err != nil {
		return report, err
	}
	defer prRows.Close()
	prByCohort := map[bool]codingImpactPRRow{}
	for prRows.Next() {
		var row codingImpactPRRow
		if err := prRows.Scan(&row.AIAssisted, &row.PRSampleSize, &row.MergedPRSampleSize,
			&row.CycleSamples, &row.CycleMedian, &row.CycleP90, &row.ReworkNumerator,
			&row.ReworkDenominator, &row.ReworkPRSamples, &row.CleanPRs); err != nil {
			return report, err
		}
		prByCohort[row.AIAssisted] = row
	}
	if err := prRows.Err(); err != nil {
		return report, err
	}

	// 2. Work-item cycle time by the documented work-item cohort rule.
	workRows, err := s.pool.Query(ctx, `
		WITH classified AS (
			SELECT w.id, w.status, w.created_at, w.updated_at,
			       CASE WHEN (sg.ai_involvement IS NOT NULL AND sg.ai_involvement <> 'none')
			                 OR EXISTS (
			                   SELECT 1 FROM pr_review_metrics pr
			                   WHERE pr.project_id = w.project_id AND pr.work_item_id = w.id AND pr.ai_assisted
			                 )
			            THEN 'ai_assisted' ELSE 'non_ai' END AS cohort
			FROM work_items w
			LEFT JOIN work_item_spec_gates sg
			       ON sg.work_item_id = w.id AND sg.project_id = w.project_id
			WHERE w.project_id = $1::uuid AND w.created_at >= $2
		)
		SELECT c.cohort,
		       count(*)::int,
		       count(*) FILTER (WHERE COALESCE(ws.category, CASE c.status WHEN 'done' THEN 'done' WHEN 'closed' THEN 'done' ELSE 'todo' END) = 'done')::int,
		       count(*) FILTER (WHERE COALESCE(ws.category, CASE c.status WHEN 'done' THEN 'done' WHEN 'closed' THEN 'done' ELSE 'todo' END) = 'done' AND c.updated_at >= c.created_at)::int,
		       percentile_cont(0.5) WITHIN GROUP (ORDER BY CASE WHEN COALESCE(ws.category, CASE c.status WHEN 'done' THEN 'done' WHEN 'closed' THEN 'done' ELSE 'todo' END) = 'done' AND c.updated_at >= c.created_at THEN extract(epoch FROM (c.updated_at - c.created_at))/3600.0 END),
		       percentile_cont(0.9) WITHIN GROUP (ORDER BY CASE WHEN COALESCE(ws.category, CASE c.status WHEN 'done' THEN 'done' WHEN 'closed' THEN 'done' ELSE 'todo' END) = 'done' AND c.updated_at >= c.created_at THEN extract(epoch FROM (c.updated_at - c.created_at))/3600.0 END)
		FROM classified c
		LEFT JOIN workflow_statuses ws ON ws.project_id = $1::uuid AND ws.key = c.status
		GROUP BY c.cohort`, projectID, cutoff)
	if err != nil {
		return report, err
	}
	defer workRows.Close()
	workByCohort := map[string]codingImpactWorkItemRow{}
	for workRows.Next() {
		var row codingImpactWorkItemRow
		if err := workRows.Scan(&row.Cohort, &row.Total, &row.Done, &row.CycleSamples,
			&row.CycleMedian, &row.CycleP90); err != nil {
			return report, err
		}
		workByCohort[row.Cohort] = row
	}
	if err := workRows.Err(); err != nil {
		return report, err
	}

	// 3. AI cost attribution by work item, with an explicit unattributed bucket.
	costRows, err := s.pool.Query(ctx, `
		WITH records AS (
			SELECT u.cost_usd,
			       CASE
			         WHEN u.work_item_id IS NOT NULL AND EXISTS (
			           SELECT 1 FROM work_items w
			           WHERE w.id = u.work_item_id AND w.project_id = $1::uuid
			         ) THEN
			           CASE WHEN EXISTS (
			             SELECT 1 FROM work_items w
			             LEFT JOIN work_item_spec_gates sg
			                    ON sg.work_item_id = w.id AND sg.project_id = w.project_id
			             WHERE w.id = u.work_item_id AND w.project_id = $1::uuid
			               AND ((sg.ai_involvement IS NOT NULL AND sg.ai_involvement <> 'none')
			                    OR EXISTS (
			                      SELECT 1 FROM pr_review_metrics pr
			                      WHERE pr.project_id = w.project_id AND pr.work_item_id = w.id AND pr.ai_assisted
			                    ))
			           ) THEN 'ai_assisted' ELSE 'non_ai' END
			         ELSE 'unattributed'
			       END AS cohort
			FROM ai_usage_records u
			WHERE u.project_id = $1::uuid AND u.created_at >= $2
		)
		SELECT cohort, count(*)::int, count(cost_usd)::int, sum(cost_usd)
		FROM records GROUP BY cohort`, projectID, cutoff)
	if err != nil {
		return report, err
	}
	defer costRows.Close()
	costByCohort := map[string]codingImpactCostRow{}
	for costRows.Next() {
		var row codingImpactCostRow
		if err := costRows.Scan(&row.Cohort, &row.Total, &row.Priced, &row.CostUSD); err != nil {
			return report, err
		}
		costByCohort[row.Cohort] = row
	}
	if err := costRows.Err(); err != nil {
		return report, err
	}

	applyPR := func(target *CodingImpactCohort, ai bool) {
		row := prByCohort[ai]
		target.PRSampleSize = row.PRSampleSize
		target.MergedPRSampleSize = row.MergedPRSampleSize
		target.CycleTimeHours = codingImpactDistribution(row.CycleSamples, row.CycleMedian, row.CycleP90)
		target.ReworkRatePct = codingImpactPct(row.ReworkNumerator, row.ReworkDenominator)
		target.ReworkNumerator = int(row.ReworkNumerator)
		target.ReworkDenominator = int(row.ReworkDenominator)
		target.QualityDenominator = row.MergedPRSampleSize
		target.QualityCleanPRCount = row.CleanPRs
		if row.MergedPRSampleSize > 0 {
			value := roundCodingImpact(float64(row.CleanPRs)/float64(row.MergedPRSampleSize)*100, 2)
			target.QualityCleanPRRatePct = &value
		}
	}
	applyPR(&report.Cohorts.AIAssisted, true)
	applyPR(&report.Cohorts.NonAI, false)

	applyWork := func(target *CodingImpactCohort, cohort string) {
		row := workByCohort[cohort]
		target.WorkItemSampleSize = row.Total
		target.WorkItemDoneSampleSize = row.Done
		target.WorkItemCycleTimeHours = codingImpactDistribution(row.CycleSamples, row.CycleMedian, row.CycleP90)
	}
	applyWork(&report.Cohorts.AIAssisted, "ai_assisted")
	applyWork(&report.Cohorts.NonAI, "non_ai")

	applyCost := func(target *CodingImpactCohort, cohort string) {
		row := costByCohort[cohort]
		target.AICostSampleCount = row.Total
		target.AICostMissingCount = row.Total - row.Priced
		if row.Total > 0 && row.Priced == row.Total && row.CostUSD != nil {
			value := roundCodingImpact(*row.CostUSD, 6)
			target.AICostUSD = &value
		}
	}
	applyCost(&report.Cohorts.AIAssisted, "ai_assisted")
	applyCost(&report.Cohorts.NonAI, "non_ai")
	if row, ok := costByCohort["unattributed"]; ok {
		report.UnattributedAICostSampleCount = row.Total
		report.UnattributedAICostMissingCount = row.Total - row.Priced
		if row.Total > 0 && row.Priced == row.Total && row.CostUSD != nil {
			value := roundCodingImpact(*row.CostUSD, 6)
			report.UnattributedAICostUSD = &value
		}
	}

	report.Comparison.CycleTimeMedianHoursDelta = codingImpactDelta(
		medianOf(report.Cohorts.AIAssisted.CycleTimeHours),
		medianOf(report.Cohorts.NonAI.CycleTimeHours), 2)
	report.Comparison.ReworkRatePctDelta = codingImpactDelta(
		report.Cohorts.AIAssisted.ReworkRatePct, report.Cohorts.NonAI.ReworkRatePct, 2)
	report.Comparison.QualityCleanPRRatePctDelta = codingImpactDelta(
		report.Cohorts.AIAssisted.QualityCleanPRRatePct, report.Cohorts.NonAI.QualityCleanPRRatePct, 2)
	report.Comparison.WorkItemCycleMedianHoursDelta = codingImpactDelta(
		medianOf(report.Cohorts.AIAssisted.WorkItemCycleTimeHours),
		medianOf(report.Cohorts.NonAI.WorkItemCycleTimeHours), 2)
	report.Comparison.AICostUSDDelta = codingImpactDelta(
		report.Cohorts.AIAssisted.AICostUSD, report.Cohorts.NonAI.AICostUSD, 6)

	return report, nil
}

func medianOf(distribution *CodingImpactDistribution) *float64 {
	if distribution == nil {
		return nil
	}
	return distribution.Median
}
