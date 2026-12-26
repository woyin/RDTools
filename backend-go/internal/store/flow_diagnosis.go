package store

import (
	"context"
	"encoding/json"
	"fmt"
	"math"
	"sort"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

const (
	flowDiagnosisMaxWorkItems       = 500
	flowDiagnosisMaxHistoryEvents   = 2000
	flowDiagnosisMaxItemsPerSection = 20

	flowWaitingWarnDays             = 3
	flowWaitingCritDays             = 7
	flowBacklogWarnCount            = 10
	flowBacklogCritCount            = 20
	flowRepeatedTransitionWarnCount = 4
	flowRepeatedTransitionCritCount = 6
	flowAbnormalReworkWarnCount     = 1
	flowAbnormalReworkCritCount     = 2
)

// FlowDiagnosisThresholds carries the read-only thresholds used by flow diagnosis.
type FlowDiagnosisThresholds struct {
	WaitingWarnDays             int `json:"waiting_warn_days"`
	WaitingCritDays             int `json:"waiting_crit_days"`
	BacklogWarnCount            int `json:"backlog_warn_count"`
	BacklogCritCount            int `json:"backlog_crit_count"`
	RepeatedTransitionWarnCount int `json:"repeated_transition_warn_count"`
	RepeatedTransitionCritCount int `json:"repeated_transition_crit_count"`
	AbnormalReworkWarnCount     int `json:"abnormal_rework_warn_count"`
	AbnormalReworkCritCount     int `json:"abnormal_rework_crit_count"`
}

// FlowDiagnosisLimits reports the query caps applied to this diagnosis.
type FlowDiagnosisLimits struct {
	MaxWorkItems         int `json:"max_work_items"`
	MaxHistoryEvents     int `json:"max_history_events"`
	MaxItemsPerDiagnosis int `json:"max_items_per_diagnosis"`
}

// FlowDiagnosisTransition is one status transition observed in audit history.
type FlowDiagnosisTransition struct {
	FromStatus string    `json:"from_status"`
	ToStatus   string    `json:"to_status"`
	OccurredAt time.Time `json:"occurred_at"`
	Kind       string    `json:"kind,omitempty"`
}

// FlowDiagnosisItem locates one real work item implicated by a diagnosis.
type FlowDiagnosisItem struct {
	ID                  string                    `json:"id"`
	WorkItemID          string                    `json:"work_item_id"`
	ProjectID           string                    `json:"project_id"`
	Title               string                    `json:"title"`
	Status              string                    `json:"status"`
	StatusCategory      string                    `json:"status_category"`
	OwnerID             *string                   `json:"owner_id"`
	ReporterID          *string                   `json:"reporter_id"`
	WaitingDays         float64                   `json:"waiting_days"`
	TransitionCount     int                       `json:"transition_count"`
	ReworkCount         int                       `json:"rework_count"`
	LastStatusChangedAt *time.Time                `json:"last_status_changed_at,omitempty"`
	CreatedAt           time.Time                 `json:"created_at"`
	UpdatedAt           time.Time                 `json:"updated_at"`
	Severity            string                    `json:"severity"`
	Reasons             []string                  `json:"reasons"`
	Transitions         []FlowDiagnosisTransition `json:"transitions,omitempty"`
}

// FlowDiagnosisCategory groups one diagnosis dimension and its locatable items.
type FlowDiagnosisCategory struct {
	Kind           string              `json:"kind"`
	Title          string              `json:"title"`
	Severity       string              `json:"severity"`
	Count          int                 `json:"count"`
	Threshold      map[string]any      `json:"threshold"`
	Items          []FlowDiagnosisItem `json:"items"`
	Truncated      bool                `json:"truncated"`
	Recommendation string              `json:"recommendation"`
}

// FlowDiagnosisSummary aggregates the counts used by the dashboard card.
type FlowDiagnosisSummary struct {
	ActiveWorkItems         int    `json:"active_work_items"`
	WaitingItems            int    `json:"waiting_items"`
	BacklogItems            int    `json:"backlog_items"`
	RepeatedTransitionItems int    `json:"repeated_transition_items"`
	AbnormalReworkItems     int    `json:"abnormal_rework_items"`
	Severity                string `json:"severity"`
}

// FlowDiagnosisResult is the GET flow-diagnosis response.
type FlowDiagnosisResult struct {
	ProjectID       string                  `json:"project_id"`
	GeneratedAt     time.Time               `json:"generated_at"`
	Limits          FlowDiagnosisLimits     `json:"limits"`
	Thresholds      FlowDiagnosisThresholds `json:"thresholds"`
	Summary         FlowDiagnosisSummary    `json:"summary"`
	Diagnoses       []FlowDiagnosisCategory `json:"diagnoses"`
	Recommendations []string                `json:"recommendations"`
}

func flowDiagnosisDefaults() (FlowDiagnosisThresholds, FlowDiagnosisLimits) {
	return FlowDiagnosisThresholds{
		WaitingWarnDays:             flowWaitingWarnDays,
		WaitingCritDays:             flowWaitingCritDays,
		BacklogWarnCount:            flowBacklogWarnCount,
		BacklogCritCount:            flowBacklogCritCount,
		RepeatedTransitionWarnCount: flowRepeatedTransitionWarnCount,
		RepeatedTransitionCritCount: flowRepeatedTransitionCritCount,
		AbnormalReworkWarnCount:     flowAbnormalReworkWarnCount,
		AbnormalReworkCritCount:     flowAbnormalReworkCritCount,
	}, FlowDiagnosisLimits{
		MaxWorkItems:         flowDiagnosisMaxWorkItems,
		MaxHistoryEvents:     flowDiagnosisMaxHistoryEvents,
		MaxItemsPerDiagnosis: flowDiagnosisMaxItemsPerSection,
	}
}

func flowSeverityForCount(count, warn, crit int) string {
	if count >= crit {
		return "critical"
	}
	if count >= warn {
		return "warning"
	}
	return "ok"
}

func flowSeverityForDays(days float64, warn, crit int) string {
	if days >= float64(crit) {
		return "critical"
	}
	if days >= float64(warn) {
		return "warning"
	}
	return "ok"
}

func flowSeverityRank(severity string) int {
	switch severity {
	case "critical":
		return 3
	case "warning":
		return 2
	default:
		return 1
	}
}

func flowMaxSeverity(current, next string) string {
	if flowSeverityRank(next) > flowSeverityRank(current) {
		return next
	}
	return current
}

// flowReworkKind classifies one transition as abnormal rework, if applicable.
func flowReworkKind(from, to string, categories map[string]string) string {
	if from == "" || to == "" {
		return ""
	}
	fromCategory := flowStatusCategory(categories, from)
	toCategory := flowStatusCategory(categories, to)
	if fromCategory == "done" && toCategory != "done" {
		return "reopened_from_done"
	}
	if from == "needs_validation" && (to == "in_progress" || to == "needs_review" || to == "needs_triage" || to == "ready_for_planning") {
		return "validation_regression"
	}
	return ""
}

func flowStatusCategory(categories map[string]string, key string) string {
	if category, ok := categories[key]; ok {
		return category
	}
	if category, ok := builtInStatusCategories[key]; ok {
		return category
	}
	return "todo"
}

type flowWorkItemRow struct {
	ID         string
	Title      string
	Status     string
	OwnerID    *string
	ReporterID *string
	CreatedAt  time.Time
	UpdatedAt  time.Time
}

type flowHistoryRow struct {
	EntityID  string
	Changes   *string
	CreatedAt time.Time
}

type flowItemState struct {
	row             flowWorkItemRow
	category        string
	transitions     []FlowDiagnosisTransition
	transitionCount int
	reworkCount     int
	reworkKinds     map[string]bool
	lastStatusAt    time.Time
	waitingDays     float64
}

func (s *Store) flowStatusCategories(ctx context.Context, projectID string) (map[string]string, error) {
	categories := make(map[string]string, len(builtInStatusCategories))
	for key, category := range builtInStatusCategories {
		categories[key] = category
	}
	rows, err := s.pool.Query(ctx, `SELECT key, category FROM workflow_statuses WHERE project_id=$1::uuid`, projectID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var key, category string
		if err := rows.Scan(&key, &category); err != nil {
			return nil, err
		}
		categories[key] = category
	}
	return categories, rows.Err()
}

func (s *Store) flowLoadWorkItems(ctx context.Context, p authz.Principal, projectID string) ([]flowWorkItemRow, error) {
	if !p.IsAdmin {
		allowed, err := authz.Allowed(ctx, s.pool, p, &projectID, authz.ResourceWorkItems, authz.ActionView)
		if err != nil {
			return nil, err
		}
		if !allowed {
			return []flowWorkItemRow{}, nil
		}
	}
	query := `SELECT w.id::text, w.title, w.status, w.owner_id::text, w.reporter_id::text, w.created_at, w.updated_at
		FROM work_items w
		WHERE w.project_id=$1::uuid AND lower(w.status) <> 'archived'`
	args := []any{projectID}
	if !p.IsAdmin {
		args = append(args, p.UserID)
		query += ` AND ` + authz.VisibilityClause(fmt.Sprintf("$%d", len(args)))
	}
	args = append(args, flowDiagnosisMaxWorkItems)
	query += fmt.Sprintf(` ORDER BY w.created_at ASC, w.id ASC LIMIT $%d`, len(args))
	rows, err := s.pool.Query(ctx, query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []flowWorkItemRow{}
	for rows.Next() {
		var row flowWorkItemRow
		if err := rows.Scan(&row.ID, &row.Title, &row.Status, &row.OwnerID, &row.ReporterID, &row.CreatedAt, &row.UpdatedAt); err != nil {
			return nil, err
		}
		out = append(out, row)
	}
	return out, rows.Err()
}

func (s *Store) flowLoadHistory(ctx context.Context, p authz.Principal, projectID string, ids []string) ([]flowHistoryRow, error) {
	if len(ids) == 0 {
		return []flowHistoryRow{}, nil
	}
	query := `SELECT a.entity_id::text, a.changes, a.created_at
		FROM audit_logs a
		JOIN work_items w ON w.id::text = a.entity_id
		WHERE w.project_id=$1::uuid AND lower(w.status) <> 'archived'
		  AND a.entity_type='work_item'
		  AND a.action IN ('work_item.status_change','work_item.bulk_status_change')`
	args := []any{projectID}
	if !p.IsAdmin {
		args = append(args, p.UserID)
		query += ` AND ` + authz.VisibilityClause(fmt.Sprintf("$%d", len(args)))
	}
	args = append(args, ids)
	query += fmt.Sprintf(` AND a.entity_id = ANY($%d::text[])`, len(args))
	args = append(args, flowDiagnosisMaxHistoryEvents)
	query += fmt.Sprintf(` ORDER BY a.created_at DESC, a.id DESC LIMIT $%d`, len(args))
	rows, err := s.pool.Query(ctx, query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []flowHistoryRow{}
	for rows.Next() {
		var row flowHistoryRow
		if err := rows.Scan(&row.EntityID, &row.Changes, &row.CreatedAt); err != nil {
			return nil, err
		}
		out = append(out, row)
	}
	return out, rows.Err()
}

type flowAuditPayload struct {
	FromStatus *string `json:"from_status"`
	ToStatus   *string `json:"to_status"`
}

func flowPointerText(value *string) string {
	if value == nil {
		return ""
	}
	return *value
}

func flowAnalyzeHistory(states map[string]*flowItemState, history []flowHistoryRow, categories map[string]string) {
	for _, row := range history {
		state, ok := states[row.EntityID]
		if !ok {
			continue
		}
		state.transitionCount++
		if row.CreatedAt.After(state.lastStatusAt) {
			state.lastStatusAt = row.CreatedAt
		}
		if row.Changes == nil {
			continue
		}
		var payload flowAuditPayload
		if err := json.Unmarshal([]byte(*row.Changes), &payload); err != nil {
			continue
		}
		from := flowPointerText(payload.FromStatus)
		to := flowPointerText(payload.ToStatus)
		if to == "" {
			continue
		}
		transition := FlowDiagnosisTransition{FromStatus: from, ToStatus: to, OccurredAt: row.CreatedAt}
		if kind := flowReworkKind(from, to, categories); kind != "" {
			state.reworkCount++
			state.reworkKinds[kind] = true
			transition.Kind = kind
		}
		if len(state.transitions) < 10 {
			state.transitions = append(state.transitions, transition)
		}
	}
	for _, state := range states {
		if len(state.transitions) > 1 {
			for i, j := 0, len(state.transitions)-1; i < j; i, j = i+1, j-1 {
				state.transitions[i], state.transitions[j] = state.transitions[j], state.transitions[i]
			}
		}
	}
}

func flowItemBase(state *flowItemState, projectID, severity string, reasons []string) FlowDiagnosisItem {
	last := state.lastStatusAt
	item := FlowDiagnosisItem{
		ID:                  state.row.ID,
		WorkItemID:          state.row.ID,
		ProjectID:           projectID,
		Title:               state.row.Title,
		Status:              state.row.Status,
		StatusCategory:      state.category,
		OwnerID:             state.row.OwnerID,
		ReporterID:          state.row.ReporterID,
		WaitingDays:         state.waitingDays,
		TransitionCount:     state.transitionCount,
		ReworkCount:         state.reworkCount,
		LastStatusChangedAt: &last,
		CreatedAt:           state.row.CreatedAt,
		UpdatedAt:           state.row.UpdatedAt,
		Severity:            severity,
		Reasons:             reasons,
		Transitions:         state.transitions,
	}
	return item
}

func flowSortAndLimit(items []FlowDiagnosisItem, metric func(FlowDiagnosisItem) float64, limit int) ([]FlowDiagnosisItem, bool) {
	sort.SliceStable(items, func(i, j int) bool {
		ri, rj := flowSeverityRank(items[i].Severity), flowSeverityRank(items[j].Severity)
		if ri != rj {
			return ri > rj
		}
		mi, mj := metric(items[i]), metric(items[j])
		if mi != mj {
			return mi > mj
		}
		if !items[i].CreatedAt.Equal(items[j].CreatedAt) {
			return items[i].CreatedAt.Before(items[j].CreatedAt)
		}
		return items[i].ID < items[j].ID
	})
	if len(items) > limit {
		return items[:limit], true
	}
	return items, false
}

// FlowDiagnosis builds a read-only diagnosis of waiting, backlog, repeated
// transitions and abnormal rework for one project. It reads only existing
// work_items, workflow_statuses and audit_logs rows, excludes archived items,
// applies per-item visibility for non-admins and bounds every query.
func (s *Store) FlowDiagnosis(ctx context.Context, p authz.Principal, projectID string) (FlowDiagnosisResult, error) {
	now := time.Now().UTC()
	thresholds, limits := flowDiagnosisDefaults()
	result := FlowDiagnosisResult{
		ProjectID:       projectID,
		GeneratedAt:     now,
		Limits:          limits,
		Thresholds:      thresholds,
		Diagnoses:       []FlowDiagnosisCategory{},
		Recommendations: []string{},
	}
	categories, err := s.flowStatusCategories(ctx, projectID)
	if err != nil {
		return result, err
	}
	rows, err := s.flowLoadWorkItems(ctx, p, projectID)
	if err != nil {
		return result, err
	}
	states := make(map[string]*flowItemState, len(rows))
	ids := make([]string, 0, len(rows))
	for _, row := range rows {
		state := &flowItemState{
			row:          row,
			category:     flowStatusCategory(categories, row.Status),
			reworkKinds:  map[string]bool{},
			lastStatusAt: row.CreatedAt,
		}
		states[row.ID] = state
		ids = append(ids, row.ID)
	}
	history, err := s.flowLoadHistory(ctx, p, projectID, ids)
	if err != nil {
		return result, err
	}
	flowAnalyzeHistory(states, history, categories)

	waitingItems := []FlowDiagnosisItem{}
	backlogItems := []FlowDiagnosisItem{}
	repeatedItems := []FlowDiagnosisItem{}
	reworkItems := []FlowDiagnosisItem{}
	activeCount := 0
	waitingCount, repeatedCount, reworkCount := 0, 0, 0

	for _, row := range rows {
		state := states[row.ID]
		age := now.Sub(state.lastStatusAt).Hours() / 24
		if age < 0 {
			age = 0
		}
		state.waitingDays = math.Round(age*100) / 100
		if state.category != "done" {
			activeCount++
		}
		if state.category != "done" && state.waitingDays >= float64(thresholds.WaitingWarnDays) {
			severity := flowSeverityForDays(state.waitingDays, thresholds.WaitingWarnDays, thresholds.WaitingCritDays)
			reasons := []string{fmt.Sprintf("事项在状态 %s 已等待 %.2f 天", row.Status, state.waitingDays)}
			waitingItems = append(waitingItems, flowItemBase(state, projectID, severity, reasons))
			waitingCount++
		}
		if state.category == "todo" {
			severity := flowSeverityForCount(1, thresholds.BacklogWarnCount, thresholds.BacklogCritCount)
			reasons := []string{fmt.Sprintf("事项处于待处理状态 %s", row.Status)}
			backlogItems = append(backlogItems, flowItemBase(state, projectID, severity, reasons))
		}
		if state.transitionCount >= thresholds.RepeatedTransitionWarnCount {
			severity := flowSeverityForCount(state.transitionCount, thresholds.RepeatedTransitionWarnCount, thresholds.RepeatedTransitionCritCount)
			reasons := []string{fmt.Sprintf("历史状态流转共 %d 次，超过阈值 %d", state.transitionCount, thresholds.RepeatedTransitionWarnCount)}
			repeatedItems = append(repeatedItems, flowItemBase(state, projectID, severity, reasons))
			repeatedCount++
		}
		if state.reworkCount >= thresholds.AbnormalReworkWarnCount {
			severity := flowSeverityForCount(state.reworkCount, thresholds.AbnormalReworkWarnCount, thresholds.AbnormalReworkCritCount)
			reasons := []string{fmt.Sprintf("检测到 %d 次异常返工流转", state.reworkCount)}
			if state.reworkKinds["reopened_from_done"] {
				reasons = append(reasons, "包含已完成/已关闭事项被重新打开")
			}
			if state.reworkKinds["validation_regression"] {
				reasons = append(reasons, "包含待验证事项回退到开发/评审")
			}
			reworkItems = append(reworkItems, flowItemBase(state, projectID, severity, reasons))
			reworkCount++
		}
	}

	backlogSeverity := flowSeverityForCount(len(backlogItems), thresholds.BacklogWarnCount, thresholds.BacklogCritCount)
	for i := range backlogItems {
		backlogItems[i].Severity = backlogSeverity
	}
	waitingLimit, waitingTruncated := flowSortAndLimit(waitingItems, func(i FlowDiagnosisItem) float64 { return i.WaitingDays }, limits.MaxItemsPerDiagnosis)
	backlogLimit, backlogTruncated := flowSortAndLimit(backlogItems, func(i FlowDiagnosisItem) float64 { return i.WaitingDays }, limits.MaxItemsPerDiagnosis)
	repeatedLimit, repeatedTruncated := flowSortAndLimit(repeatedItems, func(i FlowDiagnosisItem) float64 { return float64(i.TransitionCount) }, limits.MaxItemsPerDiagnosis)
	reworkLimit, reworkTruncated := flowSortAndLimit(reworkItems, func(i FlowDiagnosisItem) float64 { return float64(i.ReworkCount) }, limits.MaxItemsPerDiagnosis)

	waitingSeverity := "ok"
	for _, item := range waitingItems {
		waitingSeverity = flowMaxSeverity(waitingSeverity, item.Severity)
	}
	repeatedSeverity := flowSeverityForCount(repeatedCount, thresholds.RepeatedTransitionWarnCount, thresholds.RepeatedTransitionCritCount)
	reworkSeverity := flowSeverityForCount(reworkCount, thresholds.AbnormalReworkWarnCount, thresholds.AbnormalReworkCritCount)

	waitingRecommendation := "当前无超过阈值的等待事项，保持日常巡检。"
	if waitingSeverity != "ok" {
		waitingRecommendation = "优先处理等待最久的事项，明确责任人和下一步动作，避免继续停滞。"
	}
	backlogRecommendation := "当前无待整理/待评审/待排期积压。"
	if backlogSeverity != "ok" {
		backlogRecommendation = "积压已超过阈值，建议按优先级分批清理待整理、待评审和待排期事项。"
	} else if len(backlogItems) > 0 {
		backlogRecommendation = "存在少量待处理积压，尚未超过阈值，建议保持每日清理节奏。"
	}
	repeatedRecommendation := "当前无反复流转超过阈值的事项。"
	if repeatedSeverity != "ok" {
		repeatedRecommendation = "复核反复流转事项的需求边界与验收标准，减少无效往返和状态回弹。"
	}
	reworkRecommendation := "当前未发现异常返工流转。"
	if reworkSeverity != "ok" {
		reworkRecommendation = "复盘已完成或待验证事项回退的原因，补齐验收与测试门禁，防止重复返工。"
	}

	result.Diagnoses = []FlowDiagnosisCategory{
		{
			Kind: "waiting", Title: "等待超时", Severity: waitingSeverity, Count: waitingCount,
			Threshold: map[string]any{"warn_days": thresholds.WaitingWarnDays, "crit_days": thresholds.WaitingCritDays},
			Items:     waitingLimit, Truncated: waitingTruncated, Recommendation: waitingRecommendation,
		},
		{
			Kind: "backlog", Title: "待处理积压", Severity: backlogSeverity, Count: len(backlogItems),
			Threshold: map[string]any{"warn_count": thresholds.BacklogWarnCount, "crit_count": thresholds.BacklogCritCount},
			Items:     backlogLimit, Truncated: backlogTruncated, Recommendation: backlogRecommendation,
		},
		{
			Kind: "repeated_transition", Title: "反复流转", Severity: repeatedSeverity, Count: repeatedCount,
			Threshold: map[string]any{"warn_count": thresholds.RepeatedTransitionWarnCount, "crit_count": thresholds.RepeatedTransitionCritCount},
			Items:     repeatedLimit, Truncated: repeatedTruncated, Recommendation: repeatedRecommendation,
		},
		{
			Kind: "abnormal_rework", Title: "异常返工", Severity: reworkSeverity, Count: reworkCount,
			Threshold: map[string]any{"warn_count": thresholds.AbnormalReworkWarnCount, "crit_count": thresholds.AbnormalReworkCritCount},
			Items:     reworkLimit, Truncated: reworkTruncated, Recommendation: reworkRecommendation,
		},
	}

	overallSeverity := result.summarizeInput(len(rows), len(history))
	result.Summary = FlowDiagnosisSummary{
		ActiveWorkItems:         activeCount,
		WaitingItems:            waitingCount,
		BacklogItems:            len(backlogItems),
		RepeatedTransitionItems: repeatedCount,
		AbnormalReworkItems:     reworkCount,
		Severity:                overallSeverity,
	}
	return result, nil
}

func (result *FlowDiagnosisResult) summarizeInput(items, events int) string {
	// At an input cap, absence from a category cannot establish recovery.
	if items >= result.Limits.MaxWorkItems || events >= result.Limits.MaxHistoryEvents {
		for i := range result.Diagnoses {
			result.Diagnoses[i].Truncated = true
		}
		result.Recommendations = append(result.Recommendations, "诊断输入达到查询上限，请复核未展示事项后再判断风险是否解除。")
	}
	overallSeverity := "ok"
	for _, category := range result.Diagnoses {
		overallSeverity = flowMaxSeverity(overallSeverity, category.Severity)
		if category.Severity != "ok" {
			result.Recommendations = append(result.Recommendations, category.Recommendation)
		}
	}
	if len(result.Recommendations) == 0 {
		result.Recommendations = append(result.Recommendations, "当前未发现超过阈值的流程异常，建议保持日常巡检。")
	}
	return overallSeverity
}

// FlowDiagnosisKindLabel is a tiny helper kept for callers that need a stable
// Chinese label without duplicating the category table.
func FlowDiagnosisKindLabel(kind string) string {
	switch strings.TrimSpace(kind) {
	case "waiting":
		return "等待超时"
	case "backlog":
		return "待处理积压"
	case "repeated_transition":
		return "反复流转"
	case "abnormal_rework":
		return "异常返工"
	default:
		return kind
	}
}
