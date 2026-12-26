package store

import (
	"context"
	"encoding/json"
	"fmt"
	"math"
	"sort"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/config"
)

const (
	managementAssistantFeatureID        = "assistant"
	managementAssistantPromptVersion    = "management-assistant.v1"
	managementAssistantDefaultDays      = 30
	managementAssistantMaxDays          = 365
	managementAssistantMinDoneSamples   = 5
	managementAssistantOwnerActiveWarn  = 5
	managementAssistantMinCohortSamples = 5
)

// ManagementAssistantOptions carries the user question and explicit AI opt-in
// for one read-only management assistant request.
type ManagementAssistantOptions struct {
	Question string
	Days     int
	UseAI    bool
	AI       config.AISettings
}

// ManagementAssistantTimeWindow is the UTC observation window used by the
// management assistant and its underlying reports.
type ManagementAssistantTimeWindow struct {
	Days  int       `json:"days"`
	Start time.Time `json:"start"`
	End   time.Time `json:"end"`
}

// ManagementAssistantEvidence is one traceable read-only observation backing
// the answer, including its source, sample, threshold and observation time.
type ManagementAssistantEvidence struct {
	Source     string    `json:"source"`
	Metric     string    `json:"metric"`
	Value      any       `json:"value"`
	SampleSize *int      `json:"sample_size,omitempty"`
	Threshold  any       `json:"threshold,omitempty"`
	ObservedAt time.Time `json:"observed_at"`
	Limitation string    `json:"limitation,omitempty"`
}

// ManagementAssistantHealth summarizes FlowDiagnosis counts, thresholds and
// severity for the project.
type ManagementAssistantHealth struct {
	Severity                string                  `json:"severity"`
	ActiveWorkItems         int                     `json:"active_work_items"`
	WaitingItems            int                     `json:"waiting_items"`
	BacklogItems            int                     `json:"backlog_items"`
	RepeatedTransitionItems int                     `json:"repeated_transition_items"`
	AbnormalReworkItems     int                     `json:"abnormal_rework_items"`
	Thresholds              FlowDiagnosisThresholds `json:"thresholds"`
	Limits                  FlowDiagnosisLimits     `json:"limits"`
	Recommendations         []string                `json:"recommendations"`
	GeneratedAt             time.Time               `json:"generated_at"`
}

// ManagementAssistantDeliveryForecast predicts completion only when visible
// completed throughput has enough samples; otherwise the estimate stays null.
type ManagementAssistantDeliveryForecast struct {
	Status                  string   `json:"status"`
	Basis                   string   `json:"basis"`
	WindowDays              int      `json:"window_days"`
	VisibleItemsSample      int      `json:"visible_items_sample"`
	ActiveItems             int      `json:"active_items"`
	CompletedInWindow       int      `json:"completed_in_window"`
	SampleSize              int      `json:"sample_size"`
	MinimumDoneSamples      int      `json:"minimum_done_samples"`
	DailyThroughput         *float64 `json:"daily_throughput"`
	EstimatedDays           *int     `json:"estimated_days"`
	EstimatedCompletionDate *string  `json:"estimated_completion_date"`
	Limitations             []string `json:"limitations"`
}

// ManagementAssistantOwnerWorkload is one visible active-item count grouped
// by owner for resource bottleneck inspection.
type ManagementAssistantOwnerWorkload struct {
	OwnerID     *string `json:"owner_id"`
	ActiveItems int     `json:"active_items"`
}

// ManagementAssistantBottleneck is one resource concentration or unassigned
// workload finding with its count and threshold.
type ManagementAssistantBottleneck struct {
	Kind        string  `json:"kind"`
	Severity    string  `json:"severity"`
	OwnerID     *string `json:"owner_id,omitempty"`
	Count       int     `json:"count"`
	Threshold   any     `json:"threshold"`
	Description string  `json:"description"`
}

// ManagementAssistantResourceBottleneck summarizes visible active-item
// workload concentration and unassigned work.
type ManagementAssistantResourceBottleneck struct {
	Status                string                             `json:"status"`
	ActiveVisibleItems    int                                `json:"active_visible_items"`
	UnassignedActiveItems int                                `json:"unassigned_active_items"`
	OverloadedOwnerCount  int                                `json:"overloaded_owner_count"`
	MaxOwnerActiveItems   int                                `json:"max_owner_active_items"`
	OwnerActiveWarnCount  int                                `json:"owner_active_warn_count"`
	SampleSize            int                                `json:"sample_size"`
	Workloads             []ManagementAssistantOwnerWorkload `json:"workloads"`
	Bottlenecks           []ManagementAssistantBottleneck    `json:"bottlenecks"`
}

// ManagementAssistantAIEfficacy summarizes the observational CodingImpact
// cohorts, samples, deltas and cost caveat for AI effectiveness questions.
type ManagementAssistantAIEfficacy struct {
	EvidenceType               string                 `json:"evidence_type"`
	CausalClaimAllowed         bool                   `json:"causal_claim_allowed"`
	AIAssisted                 CodingImpactCohort     `json:"ai_assisted"`
	NonAI                      CodingImpactCohort     `json:"non_ai"`
	Comparison                 CodingImpactComparison `json:"comparison"`
	UnattributedAICostUSD      *float64               `json:"unattributed_ai_cost_usd"`
	MinimumCohortSample        int                    `json:"minimum_cohort_sample"`
	AIAssistedSampleSufficient bool                   `json:"ai_assisted_sample_sufficient"`
	NonAISampleSufficient      bool                   `json:"non_ai_sample_sufficient"`
	Caveat                     string                 `json:"caveat"`
}

// ManagementAssistantAI records the explicit optional AI call metadata and
// the desensitized aggregate-only data boundary.
type ManagementAssistantAI struct {
	Used          bool   `json:"used"`
	FeatureID     string `json:"feature_id"`
	PromptVersion string `json:"prompt_version"`
	Model         string `json:"model,omitempty"`
	Content       string `json:"content,omitempty"`
	DataBoundary  string `json:"data_boundary"`
}

// ManagementAssistantResult is the POST management-assistant response. It is
// read-only, traceable and never executes actions.
type ManagementAssistantResult struct {
	ProjectID           string                                `json:"project_id"`
	GeneratedAt         time.Time                             `json:"generated_at"`
	Question            string                                `json:"question"`
	Intent              string                                `json:"intent"`
	Answer              string                                `json:"answer"`
	ReadOnly            bool                                  `json:"read_only"`
	AutoActionsExecuted bool                                  `json:"auto_actions_executed"`
	TimeWindow          ManagementAssistantTimeWindow         `json:"time_window"`
	FlowDiagnosis       FlowDiagnosisResult                   `json:"flow_diagnosis"`
	CodingImpact        CodingImpactReport                    `json:"coding_impact"`
	Health              ManagementAssistantHealth             `json:"health"`
	DeliveryForecast    ManagementAssistantDeliveryForecast   `json:"delivery_forecast"`
	ResourceBottlenecks ManagementAssistantResourceBottleneck `json:"resource_bottlenecks"`
	AIEfficacy          ManagementAssistantAIEfficacy         `json:"ai_efficacy"`
	Metrics             map[string]any                        `json:"metrics"`
	Samples             map[string]any                        `json:"samples"`
	Thresholds          map[string]any                        `json:"thresholds"`
	Evidence            []ManagementAssistantEvidence         `json:"evidence"`
	Limitations         []string                              `json:"limitations"`
	AI                  *ManagementAssistantAI                `json:"ai,omitempty"`
}

type managementAssistantStats struct {
	total             int
	active            int
	completedInWindow int
	unassignedActive  int
	ownerCounts       map[string]int
}

// Aggregate the full visible backlog without loading item text or applying the diagnosis sample cap.
func (s *Store) managementAssistantVisibleStats(ctx context.Context, p authz.Principal, projectID string, categories map[string]string, cutoff, now time.Time) (managementAssistantStats, error) {
	stats := managementAssistantStats{ownerCounts: map[string]int{}}
	query := `SELECT w.status, coalesce(w.owner_id::text,''), count(*), count(*) FILTER (WHERE w.updated_at BETWEEN $2 AND $3 AND w.updated_at>=w.created_at) FROM work_items w WHERE w.project_id=$1::uuid AND lower(w.status)<>'archived'`
	args := []any{projectID, cutoff, now}
	if !p.IsAdmin {
		query += " AND " + authz.VisibilityClause("$4")
		args = append(args, p.UserID)
	}
	rows, err := s.pool.Query(ctx, query+" GROUP BY 1,2", args...)
	if err != nil {
		return stats, err
	}
	defer rows.Close()
	for rows.Next() {
		var status, owner string
		var count, recent int
		if err := rows.Scan(&status, &owner, &count, &recent); err != nil {
			return stats, err
		}
		stats.total += count
		if flowStatusCategory(categories, status) == "done" {
			stats.completedInWindow += recent
			continue
		}
		stats.active += count
		if owner == "" {
			stats.unassignedActive += count
		} else {
			stats.ownerCounts[owner] += count
		}
	}
	return stats, rows.Err()
}

func managementAssistantHealth(flow FlowDiagnosisResult) ManagementAssistantHealth {
	recommendations := append([]string{}, flow.Recommendations...)
	return ManagementAssistantHealth{
		Severity:                flow.Summary.Severity,
		ActiveWorkItems:         flow.Summary.ActiveWorkItems,
		WaitingItems:            flow.Summary.WaitingItems,
		BacklogItems:            flow.Summary.BacklogItems,
		RepeatedTransitionItems: flow.Summary.RepeatedTransitionItems,
		AbnormalReworkItems:     flow.Summary.AbnormalReworkItems,
		Thresholds:              flow.Thresholds,
		Limits:                  flow.Limits,
		Recommendations:         recommendations,
		GeneratedAt:             flow.GeneratedAt,
	}
}

func managementAssistantForecast(stats managementAssistantStats, days int, now time.Time) ManagementAssistantDeliveryForecast {
	forecast := ManagementAssistantDeliveryForecast{
		Basis:              "visible_completed_throughput",
		WindowDays:         days,
		VisibleItemsSample: stats.total,
		ActiveItems:        stats.active,
		CompletedInWindow:  stats.completedInWindow,
		SampleSize:         stats.completedInWindow,
		MinimumDoneSamples: managementAssistantMinDoneSamples,
		Limitations:        []string{},
	}
	if stats.completedInWindow > 0 {
		rate := math.Round(float64(stats.completedInWindow)/float64(days)*100) / 100
		forecast.DailyThroughput = &rate
	}
	if stats.completedInWindow < managementAssistantMinDoneSamples {
		forecast.Status = "insufficient_samples"
		forecast.Limitations = append(forecast.Limitations, fmt.Sprintf("窗口内可见已完成事项 %d 项，低于最低预测样本 %d 项，不提供完成日期预测。", stats.completedInWindow, managementAssistantMinDoneSamples))
		return forecast
	}
	if stats.active == 0 {
		forecast.Status = "no_active_items"
		zero := 0
		date := now.Format(time.DateOnly)
		forecast.EstimatedDays = &zero
		forecast.EstimatedCompletionDate = &date
		return forecast
	}
	forecast.Status = "ok"
	if forecast.DailyThroughput == nil || *forecast.DailyThroughput <= 0 {
		forecast.Status = "insufficient_samples"
		forecast.Limitations = append(forecast.Limitations, "窗口内完成吞吐为 0，无法给出有依据的完成时间预测。")
		return forecast
	}
	estimated := int(math.Ceil(float64(stats.active) * float64(days) / float64(stats.completedInWindow)))
	date := now.AddDate(0, 0, estimated).Format(time.DateOnly)
	forecast.EstimatedDays = &estimated
	forecast.EstimatedCompletionDate = &date
	return forecast
}

func managementAssistantResource(stats managementAssistantStats) ManagementAssistantResourceBottleneck {
	resource := ManagementAssistantResourceBottleneck{
		Status:                "ok",
		ActiveVisibleItems:    stats.active,
		UnassignedActiveItems: stats.unassignedActive,
		OwnerActiveWarnCount:  managementAssistantOwnerActiveWarn,
		SampleSize:            stats.active,
		Workloads:             []ManagementAssistantOwnerWorkload{},
		Bottlenecks:           []ManagementAssistantBottleneck{},
	}
	owners := make([]string, 0, len(stats.ownerCounts))
	for owner := range stats.ownerCounts {
		owners = append(owners, owner)
	}
	sort.Strings(owners)
	for _, ownerID := range owners {
		owner := ownerID
		count := stats.ownerCounts[ownerID]
		resource.Workloads = append(resource.Workloads, ManagementAssistantOwnerWorkload{OwnerID: &owner, ActiveItems: count})
		if count > resource.MaxOwnerActiveItems {
			resource.MaxOwnerActiveItems = count
		}
	}
	sort.SliceStable(resource.Workloads, func(i, j int) bool {
		if resource.Workloads[i].ActiveItems != resource.Workloads[j].ActiveItems {
			return resource.Workloads[i].ActiveItems > resource.Workloads[j].ActiveItems
		}
		return managementAssistantOwnerValue(resource.Workloads[i].OwnerID) < managementAssistantOwnerValue(resource.Workloads[j].OwnerID)
	})
	for i := range resource.Workloads {
		workload := resource.Workloads[i]
		if workload.ActiveItems < managementAssistantOwnerActiveWarn {
			continue
		}
		resource.OverloadedOwnerCount++
		resource.Bottlenecks = append(resource.Bottlenecks, ManagementAssistantBottleneck{
			Kind:        "owner_active_items",
			Severity:    "warning",
			OwnerID:     workload.OwnerID,
			Count:       workload.ActiveItems,
			Threshold:   map[string]any{"warn_count": managementAssistantOwnerActiveWarn},
			Description: fmt.Sprintf("负责人当前可见活跃事项 %d 项，达到集中阈值 %d 项", workload.ActiveItems, managementAssistantOwnerActiveWarn),
		})
	}
	if stats.unassignedActive > 0 {
		resource.Bottlenecks = append(resource.Bottlenecks, ManagementAssistantBottleneck{
			Kind:        "unassigned_active_items",
			Severity:    "warning",
			Count:       stats.unassignedActive,
			Threshold:   map[string]any{"warn_count": 1},
			Description: fmt.Sprintf("存在 %d 项未分配负责人的可见活跃事项", stats.unassignedActive),
		})
	}
	if len(resource.Bottlenecks) > 0 {
		resource.Status = "warning"
	}
	return resource
}

func managementAssistantOwnerValue(owner *string) string {
	if owner == nil {
		return ""
	}
	return *owner
}

func managementAssistantAIEfficacy(impact CodingImpactReport) ManagementAssistantAIEfficacy {
	aiSample := impact.Cohorts.AIAssisted.PRSampleSize
	nonSample := impact.Cohorts.NonAI.PRSampleSize
	return ManagementAssistantAIEfficacy{
		EvidenceType:               impact.EvidenceType,
		CausalClaimAllowed:         impact.CausalClaimAllowed,
		AIAssisted:                 impact.Cohorts.AIAssisted,
		NonAI:                      impact.Cohorts.NonAI,
		Comparison:                 impact.Comparison,
		UnattributedAICostUSD:      impact.UnattributedAICostUSD,
		MinimumCohortSample:        managementAssistantMinCohortSamples,
		AIAssistedSampleSufficient: aiSample >= managementAssistantMinCohortSamples,
		NonAISampleSufficient:      nonSample >= managementAssistantMinCohortSamples,
		Caveat:                     impact.Methodology.Caveat,
	}
}

func managementAssistantIntent(question string) string {
	lower := strings.ToLower(strings.TrimSpace(question))
	switch {
	case managementAssistantContainsAny(lower, "健康", "风险", "状态", "异常", "卡住", "怎么样"):
		return "health"
	case managementAssistantContainsAny(lower, "预测", "交付", "完成", "多久", "何时", "工期", "进度"):
		return "delivery"
	case managementAssistantContainsAny(lower, "资源", "瓶颈", "负载", "人力", "忙", "分配"):
		return "resource"
	case managementAssistantContainsAny(lower, "ai", "效能", "效率", "成本", "投入", "影响"):
		return "ai_efficacy"
	default:
		return "overview"
	}
}

func managementAssistantContainsAny(text string, terms ...string) bool {
	for _, term := range terms {
		if strings.Contains(text, term) {
			return true
		}
	}
	return false
}

func managementAssistantLimitations(result ManagementAssistantResult) []string {
	limitations := []string{
		"本回答为只读分析，仅基于当前项目可见事项、FlowDiagnosis 与 CodingImpact 的已观测数据，不自动执行任何动作。",
		fmt.Sprintf("时间窗口为最近 %d 天（%s 至 %s，UTC）；可见事项与历史事件受既有查询上限约束。", result.TimeWindow.Days, result.TimeWindow.Start.Format(time.RFC3339), result.TimeWindow.End.Format(time.RFC3339)),
		"交付预测按已完成事项最后更新时间估算吞吐，完成后的编辑可能影响结果。未计入依赖、工时、请假或外部阻塞。",
		"资源瓶颈仅统计可见活跃事项的负责人分布，不代表真实工时或产能。",
		"AI 效能为观察性关联，不代表因果效应；缺失指标保持为空，不补零。",
	}
	limitations = append(limitations, result.DeliveryForecast.Limitations...)
	return limitations
}

func managementAssistantThresholds(result ManagementAssistantResult) map[string]any {
	return map[string]any{
		"flow_diagnosis":                   result.FlowDiagnosis.Thresholds,
		"delivery_min_done_samples":        managementAssistantMinDoneSamples,
		"resource_owner_active_warn_count": managementAssistantOwnerActiveWarn,
		"ai_efficacy_min_cohort_samples":   managementAssistantMinCohortSamples,
	}
}

func managementAssistantSamples(result ManagementAssistantResult) map[string]any {
	return map[string]any{
		"flow_diagnosis": map[string]any{
			"active_work_items":         result.Health.ActiveWorkItems,
			"waiting_items":             result.Health.WaitingItems,
			"backlog_items":             result.Health.BacklogItems,
			"repeated_transition_items": result.Health.RepeatedTransitionItems,
			"abnormal_rework_items":     result.Health.AbnormalReworkItems,
			"limits":                    result.Health.Limits,
		},
		"visible_work_items": map[string]any{
			"total":               result.DeliveryForecast.VisibleItemsSample,
			"active":              result.DeliveryForecast.ActiveItems,
			"completed_in_window": result.DeliveryForecast.CompletedInWindow,
		},
		"delivery": map[string]any{
			"sample_size":               result.DeliveryForecast.SampleSize,
			"minimum_done_samples":      result.DeliveryForecast.MinimumDoneSamples,
			"window_days":               result.DeliveryForecast.WindowDays,
			"estimated_days":            result.DeliveryForecast.EstimatedDays,
			"estimated_completion_date": result.DeliveryForecast.EstimatedCompletionDate,
		},
		"coding_impact": map[string]any{
			"ai_assisted_pr_sample_size":        result.CodingImpact.Cohorts.AIAssisted.PRSampleSize,
			"non_ai_pr_sample_size":             result.CodingImpact.Cohorts.NonAI.PRSampleSize,
			"ai_assisted_work_item_sample_size": result.CodingImpact.Cohorts.AIAssisted.WorkItemSampleSize,
			"non_ai_work_item_sample_size":      result.CodingImpact.Cohorts.NonAI.WorkItemSampleSize,
			"ai_cost_sample_count":              result.CodingImpact.Cohorts.AIAssisted.AICostSampleCount,
			"unattributed_ai_cost_sample_count": result.CodingImpact.UnattributedAICostSampleCount,
		},
	}
}

func managementAssistantMetrics(result ManagementAssistantResult) map[string]any {
	return map[string]any{
		"health_severity":                   result.Health.Severity,
		"waiting_items":                     result.Health.WaitingItems,
		"backlog_items":                     result.Health.BacklogItems,
		"repeated_transition_items":         result.Health.RepeatedTransitionItems,
		"abnormal_rework_items":             result.Health.AbnormalReworkItems,
		"active_visible_items":              result.DeliveryForecast.ActiveItems,
		"completed_visible_items_in_window": result.DeliveryForecast.CompletedInWindow,
		"daily_throughput":                  result.DeliveryForecast.DailyThroughput,
		"estimated_days":                    result.DeliveryForecast.EstimatedDays,
		"unassigned_active_items":           result.ResourceBottlenecks.UnassignedActiveItems,
		"overloaded_owner_count":            result.ResourceBottlenecks.OverloadedOwnerCount,
		"max_owner_active_items":            result.ResourceBottlenecks.MaxOwnerActiveItems,
		"ai_efficacy_interpretation":        result.AIEfficacy.Comparison.Interpretation,
		"ai_assisted_pr_sample_size":        result.AIEfficacy.AIAssisted.PRSampleSize,
		"non_ai_pr_sample_size":             result.AIEfficacy.NonAI.PRSampleSize,
	}
}

func managementAssistantEvidence(result ManagementAssistantResult, now time.Time) []ManagementAssistantEvidence {
	evidence := []ManagementAssistantEvidence{}
	evidence = append(evidence, managementAssistantFlowEvidence(result, now)...)
	evidence = append(evidence, managementAssistantDeliveryEvidence(result, now)...)
	evidence = append(evidence, managementAssistantResourceEvidence(result, now)...)
	evidence = append(evidence, managementAssistantAIEvidence(result, now)...)
	return evidence
}

func managementAssistantFlowEvidence(result ManagementAssistantResult, now time.Time) []ManagementAssistantEvidence {
	flow := result.FlowDiagnosis
	waitingThreshold := map[string]any{"warn_days": flow.Thresholds.WaitingWarnDays, "crit_days": flow.Thresholds.WaitingCritDays}
	return []ManagementAssistantEvidence{
		{Source: "flow_diagnosis", Metric: "health_severity", Value: flow.Summary.Severity, SampleSize: managementAssistantInt(flow.Summary.ActiveWorkItems), ObservedAt: flow.GeneratedAt, Limitation: "仅覆盖当前项目可见且未归档事项"},
		{Source: "flow_diagnosis", Metric: "waiting_items", Value: flow.Summary.WaitingItems, SampleSize: managementAssistantInt(flow.Summary.ActiveWorkItems), Threshold: waitingThreshold, ObservedAt: flow.GeneratedAt},
		{Source: "flow_diagnosis", Metric: "backlog_items", Value: flow.Summary.BacklogItems, SampleSize: managementAssistantInt(flow.Summary.ActiveWorkItems), Threshold: map[string]any{"warn_count": flow.Thresholds.BacklogWarnCount, "crit_count": flow.Thresholds.BacklogCritCount}, ObservedAt: flow.GeneratedAt},
		{Source: "flow_diagnosis", Metric: "repeated_transition_items", Value: flow.Summary.RepeatedTransitionItems, SampleSize: managementAssistantInt(flow.Summary.ActiveWorkItems), Threshold: map[string]any{"warn_count": flow.Thresholds.RepeatedTransitionWarnCount, "crit_count": flow.Thresholds.RepeatedTransitionCritCount}, ObservedAt: flow.GeneratedAt},
		{Source: "flow_diagnosis", Metric: "abnormal_rework_items", Value: flow.Summary.AbnormalReworkItems, SampleSize: managementAssistantInt(flow.Summary.ActiveWorkItems), Threshold: map[string]any{"warn_count": flow.Thresholds.AbnormalReworkWarnCount, "crit_count": flow.Thresholds.AbnormalReworkCritCount}, ObservedAt: flow.GeneratedAt},
		{Source: "flow_diagnosis", Metric: "observed_at", Value: flow.GeneratedAt, ObservedAt: flow.GeneratedAt, Limitation: fmt.Sprintf("最多读取 %d 条可见事项与 %d 条历史事件", flow.Limits.MaxWorkItems, flow.Limits.MaxHistoryEvents)},
	}
}

func managementAssistantDeliveryEvidence(result ManagementAssistantResult, now time.Time) []ManagementAssistantEvidence {
	forecast := result.DeliveryForecast
	var estimated any
	if forecast.EstimatedDays != nil {
		estimated = *forecast.EstimatedDays
	}
	var estimatedDate any
	if forecast.EstimatedCompletionDate != nil {
		estimatedDate = *forecast.EstimatedCompletionDate
	}
	limitation := ""
	if len(forecast.Limitations) > 0 {
		limitation = forecast.Limitations[0]
	}
	return []ManagementAssistantEvidence{
		{Source: "visible_work_items", Metric: "completed_in_window", Value: forecast.CompletedInWindow, SampleSize: managementAssistantInt(forecast.VisibleItemsSample), Threshold: map[string]any{"minimum_done_samples": forecast.MinimumDoneSamples, "window_days": forecast.WindowDays}, ObservedAt: now, Limitation: limitation},
		{Source: "visible_work_items", Metric: "daily_throughput", Value: forecast.DailyThroughput, SampleSize: managementAssistantInt(forecast.CompletedInWindow), ObservedAt: now, Limitation: limitation},
		{Source: "visible_work_items", Metric: "estimated_days", Value: estimated, SampleSize: managementAssistantInt(forecast.CompletedInWindow), Threshold: map[string]any{"minimum_done_samples": forecast.MinimumDoneSamples}, ObservedAt: now, Limitation: limitation},
		{Source: "visible_work_items", Metric: "estimated_completion_date", Value: estimatedDate, SampleSize: managementAssistantInt(forecast.CompletedInWindow), ObservedAt: now, Limitation: limitation},
	}
}

func managementAssistantResourceEvidence(result ManagementAssistantResult, now time.Time) []ManagementAssistantEvidence {
	resource := result.ResourceBottlenecks
	return []ManagementAssistantEvidence{
		{Source: "visible_work_items", Metric: "active_visible_items", Value: resource.ActiveVisibleItems, SampleSize: managementAssistantInt(resource.SampleSize), ObservedAt: now},
		{Source: "visible_work_items", Metric: "unassigned_active_items", Value: resource.UnassignedActiveItems, SampleSize: managementAssistantInt(resource.ActiveVisibleItems), Threshold: map[string]any{"warn_count": 1}, ObservedAt: now},
		{Source: "visible_work_items", Metric: "overloaded_owner_count", Value: resource.OverloadedOwnerCount, SampleSize: managementAssistantInt(resource.ActiveVisibleItems), Threshold: map[string]any{"owner_active_warn_count": resource.OwnerActiveWarnCount}, ObservedAt: now},
		{Source: "visible_work_items", Metric: "max_owner_active_items", Value: resource.MaxOwnerActiveItems, SampleSize: managementAssistantInt(resource.ActiveVisibleItems), Threshold: map[string]any{"owner_active_warn_count": resource.OwnerActiveWarnCount}, ObservedAt: now, Limitation: "负责人负载仅按可见活跃事项计数，不代表真实工时"},
	}
}

func managementAssistantAIEvidence(result ManagementAssistantResult, now time.Time) []ManagementAssistantEvidence {
	efficacy := result.AIEfficacy
	return []ManagementAssistantEvidence{
		{Source: "coding_impact", Metric: "ai_assisted_pr_sample_size", Value: efficacy.AIAssisted.PRSampleSize, SampleSize: managementAssistantInt(efficacy.AIAssisted.PRSampleSize), Threshold: map[string]any{"minimum_cohort_sample": efficacy.MinimumCohortSample}, ObservedAt: result.CodingImpact.GeneratedAt, Limitation: "观察性样本，不代表因果"},
		{Source: "coding_impact", Metric: "non_ai_pr_sample_size", Value: efficacy.NonAI.PRSampleSize, SampleSize: managementAssistantInt(efficacy.NonAI.PRSampleSize), Threshold: map[string]any{"minimum_cohort_sample": efficacy.MinimumCohortSample}, ObservedAt: result.CodingImpact.GeneratedAt, Limitation: "观察性样本，不代表因果"},
		{Source: "coding_impact", Metric: "cycle_time_median_hours_delta", Value: efficacy.Comparison.CycleTimeMedianHoursDelta, SampleSize: managementAssistantInt(efficacy.AIAssisted.PRSampleSize + efficacy.NonAI.PRSampleSize), ObservedAt: result.CodingImpact.GeneratedAt, Limitation: efficacy.Comparison.Interpretation},
		{Source: "coding_impact", Metric: "rework_rate_pct_delta", Value: efficacy.Comparison.ReworkRatePctDelta, SampleSize: managementAssistantInt(efficacy.AIAssisted.MergedPRSampleSize + efficacy.NonAI.MergedPRSampleSize), ObservedAt: result.CodingImpact.GeneratedAt, Limitation: efficacy.Comparison.Interpretation},
		{Source: "coding_impact", Metric: "ai_cost_usd", Value: efficacy.AIAssisted.AICostUSD, SampleSize: managementAssistantInt(efficacy.AIAssisted.AICostSampleCount), ObservedAt: result.CodingImpact.GeneratedAt, Limitation: "缺失成本保持为空，不补零"},
		{Source: "coding_impact", Metric: "causal_claim_allowed", Value: efficacy.CausalClaimAllowed, ObservedAt: result.CodingImpact.GeneratedAt, Limitation: efficacy.Caveat},
	}
}

func managementAssistantInt(value int) *int {
	return &value
}

func managementAssistantSeverityLabel(severity string) string {
	switch severity {
	case "critical":
		return "严重"
	case "warning":
		return "警告"
	default:
		return "正常"
	}
}

func managementAssistantFormatFloat(value *float64, suffix string) string {
	if value == nil {
		return "无可用样本"
	}
	return fmt.Sprintf("%.2f%s", *value, suffix)
}

func managementAssistantHealthAnswer(result ManagementAssistantResult) string {
	health := result.Health
	return fmt.Sprintf("项目健康度：%s。可见活跃事项 %d 项，等待超时 %d 项（警告阈值 %d 天/严重阈值 %d 天），待处理积压 %d 项，反复流转 %d 项，异常返工 %d 项。",
		managementAssistantSeverityLabel(health.Severity), health.ActiveWorkItems, health.WaitingItems,
		health.Thresholds.WaitingWarnDays, health.Thresholds.WaitingCritDays, health.BacklogItems,
		health.RepeatedTransitionItems, health.AbnormalReworkItems)
}

func managementAssistantForecastAnswer(result ManagementAssistantResult) string {
	forecast := result.DeliveryForecast
	switch forecast.Status {
	case "insufficient_samples":
		return fmt.Sprintf("交付预测：样本不足（窗口内可见已完成 %d 项，最低样本 %d 项），不提供完成日期预测。", forecast.CompletedInWindow, forecast.MinimumDoneSamples)
	case "no_active_items":
		return fmt.Sprintf("交付预测：当前无可见未完成事项，窗口内可见已完成 %d 项。", forecast.CompletedInWindow)
	default:
		days, date := "未知", "未知"
		if forecast.EstimatedDays != nil {
			days = fmt.Sprintf("%d", *forecast.EstimatedDays)
		}
		if forecast.EstimatedCompletionDate != nil {
			date = *forecast.EstimatedCompletionDate
		}
		return fmt.Sprintf("交付预测：按最近 %d 天可见完成吞吐 %.2f 项/天（样本 %d 项，最低样本 %d 项），当前可见活跃事项 %d 项，预计约 %s 天，日期约 %s。",
			forecast.WindowDays, managementAssistantFloatValue(forecast.DailyThroughput), forecast.SampleSize,
			forecast.MinimumDoneSamples, forecast.ActiveItems, days, date)
	}
}

func managementAssistantFloatValue(value *float64) float64 {
	if value == nil {
		return 0
	}
	return *value
}

func managementAssistantResourceAnswer(result ManagementAssistantResult) string {
	resource := result.ResourceBottlenecks
	if len(resource.Bottlenecks) == 0 {
		return fmt.Sprintf("资源瓶颈：当前可见活跃事项 %d 项，未发现超过阈值的负责人集中或未分配事项。", resource.ActiveVisibleItems)
	}
	descriptions := make([]string, 0, len(resource.Bottlenecks))
	for _, bottleneck := range resource.Bottlenecks {
		descriptions = append(descriptions, bottleneck.Description)
	}
	return "资源瓶颈：" + strings.Join(descriptions, "；") + "。"
}

func managementAssistantAIEfficacyAnswer(result ManagementAssistantResult) string {
	efficacy := result.AIEfficacy
	return fmt.Sprintf("AI 效能：观察性关联，不可作因果结论。AI 辅助 PR 样本 %d 项，非 AI PR 样本 %d 项；周期中位数差 %s，返工率差 %s，AI 成本 %s。",
		efficacy.AIAssisted.PRSampleSize, efficacy.NonAI.PRSampleSize,
		managementAssistantFormatFloat(efficacy.Comparison.CycleTimeMedianHoursDelta, " 小时"),
		managementAssistantFormatFloat(efficacy.Comparison.ReworkRatePctDelta, " 个百分点"),
		managementAssistantFormatFloat(efficacy.AIAssisted.AICostUSD, " USD"))
}

func managementAssistantAnswer(result ManagementAssistantResult) string {
	parts := []string{
		managementAssistantHealthAnswer(result),
		managementAssistantForecastAnswer(result),
		managementAssistantResourceAnswer(result),
		managementAssistantAIEfficacyAnswer(result),
		"局限：" + strings.Join(result.Limitations, "；") + "。以上为只读分析，不自动执行任何动作。",
	}
	return strings.Join(parts, "\n")
}

func managementAssistantAIPayload(result ManagementAssistantResult) map[string]any {
	return map[string]any{
		"time_window":       result.TimeWindow,
		"health":            result.Health,
		"delivery_forecast": result.DeliveryForecast,
		"resource_bottlenecks": map[string]any{
			"status":                  result.ResourceBottlenecks.Status,
			"active_visible_items":    result.ResourceBottlenecks.ActiveVisibleItems,
			"unassigned_active_items": result.ResourceBottlenecks.UnassignedActiveItems,
			"overloaded_owner_count":  result.ResourceBottlenecks.OverloadedOwnerCount,
			"max_owner_active_items":  result.ResourceBottlenecks.MaxOwnerActiveItems,
			"owner_active_warn_count": result.ResourceBottlenecks.OwnerActiveWarnCount,
			"sample_size":             result.ResourceBottlenecks.SampleSize,
			"bottleneck_count":        len(result.ResourceBottlenecks.Bottlenecks),
		},
		"ai_efficacy": map[string]any{
			"evidence_type":                   result.AIEfficacy.EvidenceType,
			"causal_claim_allowed":            result.AIEfficacy.CausalClaimAllowed,
			"minimum_cohort_sample":           result.AIEfficacy.MinimumCohortSample,
			"ai_assisted_sample_sufficient":   result.AIEfficacy.AIAssistedSampleSufficient,
			"non_ai_sample_sufficient":        result.AIEfficacy.NonAISampleSufficient,
			"ai_assisted_pr_sample_size":      result.AIEfficacy.AIAssisted.PRSampleSize,
			"non_ai_pr_sample_size":           result.AIEfficacy.NonAI.PRSampleSize,
			"cycle_time_median_hours_delta":   result.AIEfficacy.Comparison.CycleTimeMedianHoursDelta,
			"rework_rate_pct_delta":           result.AIEfficacy.Comparison.ReworkRatePctDelta,
			"quality_clean_pr_rate_pct_delta": result.AIEfficacy.Comparison.QualityCleanPRRatePctDelta,
			"ai_cost_usd":                     result.AIEfficacy.AIAssisted.AICostUSD,
			"unattributed_ai_cost_usd":        result.AIEfficacy.UnattributedAICostUSD,
			"interpretation":                  result.AIEfficacy.Comparison.Interpretation,
			"caveat":                          result.AIEfficacy.Caveat,
		},
		"limitations": result.Limitations,
	}
}

func managementAssistantModel(settings config.AISettings) string {
	provider := strings.ToLower(strings.TrimSpace(settings.DefaultProvider))
	if provider == "" {
		provider = "openai"
	}
	return strings.TrimSpace(settings.Providers[provider].Model)
}

func (s *Store) managementAssistantAI(ctx context.Context, p authz.Principal, projectID string, result *ManagementAssistantResult, question string, settings config.AISettings) error {
	payload := managementAssistantAIPayload(*result)
	raw, err := json.Marshal(payload)
	if err != nil {
		return err
	}
	messages := []ai.Message{
		{Role: "system", Content: "你是 RDTools 项目只读管理助手。仅依据提供的脱敏聚合指标用简体中文回答，必须说明样本、阈值、时间窗口与局限；不得编造预测或执行动作。"},
		{Role: "user", Content: "问题：" + question + "\n脱敏聚合指标：" + string(raw)},
	}
	userID := p.UserID
	subjectID := projectID
	usage := AIUsageInput{
		ProjectID:     projectID,
		UserID:        &userID,
		TaskType:      "management_assistant",
		FeatureID:     managementAssistantFeatureID,
		SubjectID:     &subjectID,
		PromptVersion: managementAssistantPromptVersion,
	}
	completion, err := s.CompleteScopedAI(ctx, settings, usage, messages, 2048, false)
	if err != nil {
		return err
	}
	content := strings.TrimSpace(completion.Content)
	if content == "" {
		return &AIStatusError{Status: 502, Detail: "ai_empty_assistant_response"}
	}
	result.AI = &ManagementAssistantAI{
		Used:          true,
		FeatureID:     managementAssistantFeatureID,
		PromptVersion: managementAssistantPromptVersion,
		Model:         managementAssistantModel(settings),
		Content:       content,
		DataBoundary:  "desensitized_aggregates_only",
	}
	result.Answer += "\n\nAI 解读：" + content
	return nil
}

// ManagementAssistant builds a read-only, traceable Chinese project Q&A from
// FlowDiagnosis, CodingImpact and visible work items. It never executes
// actions; when opts.UseAI is explicitly true it calls CompleteScopedAI with
// desensitized aggregates only, honoring feature switches, permissions and
// budget through the existing completion path.
func (s *Store) ManagementAssistant(ctx context.Context, p authz.Principal, projectID string, opts ManagementAssistantOptions) (ManagementAssistantResult, error) {
	days := opts.Days
	if days <= 0 {
		days = managementAssistantDefaultDays
	}
	if days > managementAssistantMaxDays {
		days = managementAssistantMaxDays
	}
	now := time.Now().UTC()
	cutoff := now.Add(-time.Duration(days) * 24 * time.Hour)
	question := strings.TrimSpace(opts.Question)
	result := ManagementAssistantResult{
		ProjectID:           projectID,
		GeneratedAt:         now,
		Question:            question,
		ReadOnly:            true,
		AutoActionsExecuted: false,
		TimeWindow:          ManagementAssistantTimeWindow{Days: days, Start: cutoff, End: now},
	}
	flow, err := s.FlowDiagnosis(ctx, p, projectID)
	if err != nil {
		return result, err
	}
	impact, err := s.GetCodingImpact(ctx, projectID, days)
	if err != nil {
		return result, err
	}
	categories, err := s.flowStatusCategories(ctx, projectID)
	if err != nil {
		return result, err
	}
	stats, err := s.managementAssistantVisibleStats(ctx, p, projectID, categories, cutoff, now)
	if err != nil {
		return result, err
	}
	result.FlowDiagnosis = flow
	result.CodingImpact = impact
	result.Health = managementAssistantHealth(flow)
	result.DeliveryForecast = managementAssistantForecast(stats, days, now)
	result.ResourceBottlenecks = managementAssistantResource(stats)
	result.AIEfficacy = managementAssistantAIEfficacy(impact)
	result.Intent = managementAssistantIntent(question)
	result.Limitations = managementAssistantLimitations(result)
	result.Thresholds = managementAssistantThresholds(result)
	result.Samples = managementAssistantSamples(result)
	result.Metrics = managementAssistantMetrics(result)
	result.Evidence = managementAssistantEvidence(result, now)
	result.Answer = managementAssistantAnswer(result)
	if opts.UseAI {
		if err := s.managementAssistantAI(ctx, p, projectID, &result, question, opts.AI); err != nil {
			return result, err
		}
	}
	return result, nil
}
