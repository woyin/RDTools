package store

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"
	"time"
)

// Sprint reports port app/sprint_reports: charts are built from persisted
// snapshots only, and missing history is reported instead of invented.
type snapshotFact struct {
	WorkItemID  string
	StoryPoints *float64
	Category    string
}

// snapshotFacts is one snapshot's aggregated numbers.
type snapshotFacts struct {
	ItemCount               int
	CompletedItemCount      int
	KnownPoints             float64
	CompletedPoints         float64
	RemainingPoints         float64
	UnknownStoryPointsCount int
	CategoryCounts          map[string]int
	CategoryPoints          map[string]float64
}

func snapshotItemFacts(snapshot SprintSnapshot) ([]snapshotFact, bool) {
	if len(snapshot.SnapshotItems) == 0 {
		return nil, false
	}
	trimmed := strings.TrimSpace(string(snapshot.SnapshotItems))
	if trimmed == "null" {
		return nil, false
	}
	var rows []struct {
		WorkItemID  string   `json:"work_item_id"`
		StoryPoints *float64 `json:"story_points"`
		Category    string   `json:"category"`
	}
	if err := json.Unmarshal([]byte(trimmed), &rows); err != nil {
		return nil, false
	}
	byID := map[string]snapshotFact{}
	order := []string{}
	for _, row := range rows {
		if row.WorkItemID == "" {
			continue
		}
		if _, seen := byID[row.WorkItemID]; !seen {
			order = append(order, row.WorkItemID)
		}
		byID[row.WorkItemID] = snapshotFact{WorkItemID: row.WorkItemID, StoryPoints: row.StoryPoints, Category: row.Category}
	}
	facts := make([]snapshotFact, 0, len(order))
	for _, id := range order {
		facts = append(facts, byID[id])
	}
	return facts, true
}

func snapshotMetrics(snapshot SprintSnapshot) snapshotFacts {
	facts, detailed := snapshotItemFacts(snapshot)
	if !detailed {
		return snapshotFacts{
			ItemCount:          snapshot.TotalItems,
			CompletedItemCount: snapshot.CompletedItems,
			KnownPoints:        snapshot.TotalPoints,
			CompletedPoints:    snapshot.CompletedPoints,
			RemainingPoints:    snapshot.TotalPoints - snapshot.CompletedPoints,
		}
	}
	metrics := snapshotFacts{
		CategoryCounts: map[string]int{"todo": 0, "in_progress": 0, "done": 0},
		CategoryPoints: map[string]float64{"todo": 0, "in_progress": 0, "done": 0},
	}
	for _, fact := range facts {
		category := fact.Category
		if _, ok := metrics.CategoryCounts[category]; !ok {
			category = "todo"
		}
		metrics.CategoryCounts[category]++
		if fact.StoryPoints == nil {
			metrics.UnknownStoryPointsCount++
			continue
		}
		points := *fact.StoryPoints
		metrics.KnownPoints += points
		metrics.CategoryPoints[category] += points
		if category == "done" {
			metrics.CompletedPoints += points
			metrics.CompletedItemCount++
		} else {
			metrics.RemainingPoints += points
		}
	}
	metrics.ItemCount = len(facts)
	return metrics
}

// scopeChange is one day-over-day scope delta.
type scopeChange struct {
	Date                           string      `json:"date"`
	AddedItems                     int         `json:"added_items"`
	AddedPoints                    pythonFloat `json:"added_points"`
	AddedUnknownStoryPointsCount   int         `json:"added_unknown_story_points_count"`
	RemovedItems                   int         `json:"removed_items"`
	RemovedPoints                  pythonFloat `json:"removed_points"`
	RemovedUnknownStoryPointsCount int         `json:"removed_unknown_story_points_count"`
	EstimateAdjustmentPoints       pythonFloat `json:"estimate_adjustment_points"`
	UnknownEstimateAdjustmentCount int         `json:"unknown_estimate_adjustment_count"`
	NetScopePoints                 pythonFloat `json:"net_scope_points"`
}

// computeScopeChange diffs two snapshots by work item: items present only in
// current count as added, items only in previous as removed, and shared items
// contribute story-point adjustments. It returns false when either snapshot
// has no per-item facts. It is pure.
func computeScopeChange(previous, current SprintSnapshot) (scopeChange, bool) {
	previousFacts, previousOK := snapshotItemFacts(previous)
	currentFacts, currentOK := snapshotItemFacts(current)
	if !previousOK || !currentOK {
		return scopeChange{}, false
	}
	previousByID := map[string]snapshotFact{}
	for _, fact := range previousFacts {
		previousByID[fact.WorkItemID] = fact
	}
	currentByID := map[string]snapshotFact{}
	for _, fact := range currentFacts {
		currentByID[fact.WorkItemID] = fact
	}
	change := scopeChange{Date: current.SnapshotDate.Format("2006-01-02")}
	addedPoints := 0.0
	removedPoints := 0.0
	for id, fact := range currentByID {
		if _, existed := previousByID[id]; existed {
			continue
		}
		change.AddedItems++
		if fact.StoryPoints == nil {
			change.AddedUnknownStoryPointsCount++
			continue
		}
		addedPoints += *fact.StoryPoints
	}
	for id, fact := range previousByID {
		if _, remains := currentByID[id]; remains {
			continue
		}
		change.RemovedItems++
		if fact.StoryPoints == nil {
			change.RemovedUnknownStoryPointsCount++
			continue
		}
		removedPoints += *fact.StoryPoints
	}
	estimateAdjustment := 0.0
	unknownAdjustments := 0
	for id, currentFact := range currentByID {
		previousFact, shared := previousByID[id]
		if !shared {
			continue
		}
		if previousFact.StoryPoints == nil || currentFact.StoryPoints == nil {
			if (previousFact.StoryPoints == nil) != (currentFact.StoryPoints == nil) {
				unknownAdjustments++
			} else if previousFact.StoryPoints != nil && currentFact.StoryPoints != nil && *previousFact.StoryPoints != *currentFact.StoryPoints {
				unknownAdjustments++
			}
			continue
		}
		estimateAdjustment += *currentFact.StoryPoints - *previousFact.StoryPoints
	}
	change.AddedPoints = pythonFloat(addedPoints)
	change.RemovedPoints = pythonFloat(removedPoints)
	change.EstimateAdjustmentPoints = pythonFloat(estimateAdjustment)
	change.UnknownEstimateAdjustmentCount = unknownAdjustments
	change.NetScopePoints = pythonFloat(addedPoints - removedPoints + estimateAdjustment)
	return change, true
}

func historyWarnings(snapshots []SprintSnapshot) []string {
	if len(snapshots) == 0 {
		return []string{"尚无每日快照，无法生成历史趋势。"}
	}
	warnings := []string{}
	legacy := false
	for _, snapshot := range snapshots {
		if _, detailed := snapshotItemFacts(snapshot); !detailed {
			legacy = true
			break
		}
	}
	if legacy {
		warnings = append(warnings, "部分历史快照没有事项明细，范围变化和状态流量无法完整重建。")
	}
	gapped := false
	for index := 1; index < len(snapshots); index++ {
		if snapshots[index].SnapshotDate.Sub(snapshots[index-1].SnapshotDate) > 24*time.Hour {
			gapped = true
			break
		}
	}
	if gapped {
		warnings = append(warnings, "快照日期不连续；缺失日期不会补造数据。")
	}
	unknown := 0
	for _, snapshot := range snapshots {
		unknown += snapshotMetrics(snapshot).UnknownStoryPointsCount
	}
	if unknown > 0 {
		warnings = append(warnings, fmt.Sprintf("快照中有 %d 条事项缺少故事点估算，图表合计只包含已估算事项。", unknown))
	}
	return warnings
}

func joinedWarnings(warnings []string) *string {
	seen := map[string]bool{}
	parts := []string{}
	for _, warning := range warnings {
		if warning == "" || seen[warning] {
			continue
		}
		seen[warning] = true
		parts = append(parts, warning)
	}
	if len(parts) == 0 {
		return nil
	}
	joined := strings.Join(parts, "；")
	return &joined
}

func scopeChanges(snapshots []SprintSnapshot) []scopeChange {
	changes := []scopeChange{}
	for index := 1; index < len(snapshots); index++ {
		if change, ok := computeScopeChange(snapshots[index-1], snapshots[index]); ok {
			changes = append(changes, change)
		}
	}
	return changes
}

// BurndownHistoryLine is one burnup line point.
type BurndownHistoryLine struct {
	Date                    string      `json:"date"`
	Points                  pythonFloat `json:"points"`
	ItemCount               int         `json:"item_count"`
	UnknownStoryPointsCount int         `json:"unknown_story_points_count"`
}

// BurndownActualPoint is one burndown actual point.
type BurndownActualPoint struct {
	Date                    string      `json:"date"`
	Points                  pythonFloat `json:"points"`
	UnknownStoryPointsCount int         `json:"unknown_story_points_count"`
}

// IdealPoint is one ideal-line point.
type IdealPoint struct {
	Date   string      `json:"date"`
	Points pythonFloat `json:"points"`
}

// BurndownData is the burndown response.
type BurndownData struct {
	SprintID        string                `json:"sprint_id"`
	SprintName      string                `json:"sprint_name"`
	StartDate       *string               `json:"start_date"`
	EndDate         *string               `json:"end_date"`
	TotalPoints     *pythonFloat          `json:"total_points"`
	IdealLine       []IdealPoint          `json:"ideal_line"`
	ActualLine      []BurndownActualPoint `json:"actual_line"`
	ScopeChangeLine []scopeChange         `json:"scope_change_line"`
	HistoryWarning  *string               `json:"history_warning"`
}

// BurnupData is the burnup response.
type BurnupData struct {
	SprintID        string                `json:"sprint_id"`
	SprintName      string                `json:"sprint_name"`
	StartDate       *string               `json:"start_date"`
	EndDate         *string               `json:"end_date"`
	ScopeLine       []BurndownHistoryLine `json:"scope_line"`
	CompletedLine   []BurndownHistoryLine `json:"completed_line"`
	ScopeChangeLine []scopeChange         `json:"scope_change_line"`
	HistoryWarning  *string               `json:"history_warning"`
}

func (s *Store) sprintAndSnapshots(ctx context.Context, sprintID string) (Sprint, []SprintSnapshot, error) {
	sprint, err := s.SprintByID(ctx, sprintID)
	if err != nil {
		return Sprint{}, nil, err
	}
	snapshots, err := s.SprintSnapshots(ctx, sprintID)
	if err != nil {
		return Sprint{}, nil, err
	}
	return sprint, snapshots, nil
}

func sprintDates(sprint Sprint) (*string, *string) {
	var start, end *string
	if sprint.StartDate != nil {
		value := sprint.StartDate.Format("2006-01-02")
		start = &value
	}
	if sprint.EndDate != nil {
		value := sprint.EndDate.Format("2006-01-02")
		end = &value
	}
	return start, end
}

// burndownIdealLine builds the straight ideal line from totalPoints on start to
// zero on end (inclusive, one point per day). It returns an empty line when end
// is before start and an error when a date is not YYYY-MM-DD. It is pure.
func burndownIdealLine(start, end string, totalPoints pythonFloat) ([]IdealPoint, error) {
	ideal := []IdealPoint{}
	startDate, err := time.Parse("2006-01-02", start)
	if err != nil {
		return nil, err
	}
	endDate, err := time.Parse("2006-01-02", end)
	if err != nil {
		return nil, err
	}
	if endDate.Before(startDate) {
		return ideal, nil
	}
	totalDays := int(endDate.Sub(startDate).Hours() / 24)
	for dayIndex := 0; dayIndex <= totalDays; dayIndex++ {
		remaining := 0.0
		if totalDays != 0 {
			remaining = roundTo(float64(totalPoints)*(1-float64(dayIndex)/float64(totalDays)), 2)
		}
		ideal = append(ideal, IdealPoint{
			Date:   startDate.AddDate(0, 0, dayIndex).Format("2006-01-02"),
			Points: pythonFloat(remaining),
		})
	}
	return ideal, nil
}

// Burndown ports get_burndown. It is read-only: the sprint and its snapshots
// are loaded without a transaction or row locks.
func (s *Store) Burndown(ctx context.Context, sprintID string) (BurndownData, error) {
	sprint, snapshots, err := s.sprintAndSnapshots(ctx, sprintID)
	if err != nil {
		return BurndownData{}, err
	}
	warnings := historyWarnings(snapshots)
	detailed := []SprintSnapshot{}
	for _, snapshot := range snapshots {
		if _, ok := snapshotItemFacts(snapshot); ok {
			detailed = append(detailed, snapshot)
		}
	}
	var initial *SprintSnapshot
	if len(detailed) > 0 {
		initial = &detailed[0]
	} else if len(snapshots) > 0 {
		initial = &snapshots[0]
	}
	var totalPoints *pythonFloat
	if initial != nil {
		value := pythonFloat(snapshotMetrics(*initial).KnownPoints)
		totalPoints = &value
	}
	actual := []BurndownActualPoint{}
	for _, snapshot := range snapshots {
		metrics := snapshotMetrics(snapshot)
		actual = append(actual, BurndownActualPoint{
			Date:                    snapshot.SnapshotDate.Format("2006-01-02"),
			Points:                  pythonFloat(metrics.RemainingPoints),
			UnknownStoryPointsCount: metrics.UnknownStoryPointsCount,
		})
	}
	changes := scopeChanges(snapshots)
	incomplete := false
	for index := 1; index < len(snapshots); index++ {
		if _, ok := snapshotItemFacts(snapshots[index]); !ok {
			incomplete = true
			break
		}
	}
	if incomplete {
		warnings = append(warnings, "无法逐日计算所有范围变化；查看每条已记录的变化明细。")
	}
	start, end := sprintDates(sprint)
	if start == nil && len(snapshots) > 0 {
		value := snapshots[0].SnapshotDate.Format("2006-01-02")
		start = &value
	}
	if end == nil && len(snapshots) > 0 {
		value := snapshots[len(snapshots)-1].SnapshotDate.Format("2006-01-02")
		end = &value
	}
	ideal := []IdealPoint{}
	if start != nil && end != nil && totalPoints != nil {
		ideal, err = burndownIdealLine(*start, *end, *totalPoints)
		if err != nil {
			return BurndownData{}, err
		}
	} else if len(snapshots) > 0 {
		warnings = append(warnings, "迭代缺少有效起止日期，无法计算理想燃尽线。")
	}
	if len(snapshots) > 0 && !anyEstimated(snapshots) {
		warnings = append(warnings, "没有已估算故事点，燃尽值未知。")
	}
	return BurndownData{
		SprintID:        sprint.ID,
		SprintName:      sprint.Name,
		StartDate:       start,
		EndDate:         end,
		TotalPoints:     totalPoints,
		IdealLine:       ideal,
		ActualLine:      actual,
		ScopeChangeLine: changes,
		HistoryWarning:  joinedWarnings(warnings),
	}, nil
}

func anyEstimated(snapshots []SprintSnapshot) bool {
	for _, snapshot := range snapshots {
		metrics := snapshotMetrics(snapshot)
		if metrics.ItemCount > metrics.UnknownStoryPointsCount {
			return true
		}
	}
	return false
}

func roundTo(value float64, digits int) float64 {
	factor := 1.0
	for index := 0; index < digits; index++ {
		factor *= 10
	}
	return float64(int64(value*factor+0.5*float64(sign(value)))) / factor
}

func sign(value float64) int {
	if value < 0 {
		return -1
	}
	return 1
}

// Burnup ports get_burnup.
func (s *Store) Burnup(ctx context.Context, sprintID string) (BurnupData, error) {
	sprint, snapshots, err := s.sprintAndSnapshots(ctx, sprintID)
	if err != nil {
		return BurnupData{}, err
	}
	warnings := historyWarnings(snapshots)
	scopeLine := []BurndownHistoryLine{}
	completedLine := []BurndownHistoryLine{}
	for _, snapshot := range snapshots {
		metrics := snapshotMetrics(snapshot)
		date := snapshot.SnapshotDate.Format("2006-01-02")
		scopeLine = append(scopeLine, BurndownHistoryLine{
			Date: date, Points: pythonFloat(metrics.KnownPoints),
			ItemCount: metrics.ItemCount, UnknownStoryPointsCount: metrics.UnknownStoryPointsCount,
		})
		completedLine = append(completedLine, BurndownHistoryLine{
			Date: date, Points: pythonFloat(metrics.CompletedPoints),
			ItemCount: metrics.ItemCount, UnknownStoryPointsCount: metrics.UnknownStoryPointsCount,
		})
	}
	if len(snapshots) > 0 && !anyEstimated(snapshots) {
		warnings = append(warnings, "没有已估算故事点，燃起值未知。")
	}
	start, end := sprintDates(sprint)
	return BurnupData{
		SprintID:        sprint.ID,
		SprintName:      sprint.Name,
		StartDate:       start,
		EndDate:         end,
		ScopeLine:       scopeLine,
		CompletedLine:   completedLine,
		ScopeChangeLine: scopeChanges(snapshots),
		HistoryWarning:  joinedWarnings(warnings),
	}, nil
}

// VelocityDataPoint is one sprint's velocity.
type VelocityDataPoint struct {
	SprintID                string       `json:"sprint_id"`
	SprintName              string       `json:"sprint_name"`
	PlannedPoints           *pythonFloat `json:"planned_points"`
	CompletedPoints         *pythonFloat `json:"completed_points"`
	UnknownStoryPointsCount int          `json:"unknown_story_points_count"`
	HistoryAvailable        bool         `json:"history_available"`
	HistoryWarning          *string      `json:"history_warning"`
}

// VelocityData is the velocity response.
type VelocityData struct {
	ProjectID       string              `json:"project_id"`
	Sprints         []VelocityDataPoint `json:"sprints"`
	AverageVelocity *pythonFloat        `json:"average_velocity"`
	HistoryWarning  *string             `json:"history_warning"`
}

// Velocity ports get_velocity.
func (s *Store) Velocity(ctx context.Context, projectID string, limit int) (VelocityData, error) {
	rows, err := s.pool.Query(ctx, sprintSelect+` WHERE s.project_id = $1::uuid AND s.status = $2
		ORDER BY s.end_date ASC, s.name ASC LIMIT $3`, projectID, SprintCompleted, limit)
	if err != nil {
		return VelocityData{}, err
	}
	sprints := []Sprint{}
	for rows.Next() {
		sprint, err := scanSprintRow(rows)
		if err != nil {
			rows.Close()
			return VelocityData{}, err
		}
		sprints = append(sprints, sprint)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return VelocityData{}, err
	}
	byS := map[string][]SprintSnapshot{}
	if len(sprints) > 0 {
		ids := make([]string, 0, len(sprints))
		for _, sprint := range sprints {
			ids = append(ids, sprint.ID)
		}
		snapshotRows, err := s.pool.Query(ctx, sprintSnapshotSelect+
			` WHERE sprint_id = ANY($1::uuid[]) ORDER BY snapshot_date, id`, ids)
		if err != nil {
			return VelocityData{}, err
		}
		for snapshotRows.Next() {
			snapshot, err := scanSprintSnapshot(snapshotRows)
			if err != nil {
				snapshotRows.Close()
				return VelocityData{}, err
			}
			byS[snapshot.SprintID] = append(byS[snapshot.SprintID], snapshot)
		}
		snapshotRows.Close()
		if err := snapshotRows.Err(); err != nil {
			return VelocityData{}, err
		}
	}
	points := []VelocityDataPoint{}
	warnings := []string{}
	velocityValues := []float64{}
	for _, sprint := range sprints {
		snapshots := byS[sprint.ID]
		detailed := []SprintSnapshot{}
		for _, snapshot := range snapshots {
			if _, ok := snapshotItemFacts(snapshot); ok {
				detailed = append(detailed, snapshot)
			}
		}
		point := VelocityDataPoint{SprintID: sprint.ID, SprintName: sprint.Name}
		switch {
		case len(detailed) > 0:
			first := snapshotMetrics(detailed[0])
			latest := snapshotMetrics(detailed[len(detailed)-1])
			planned := pythonFloat(first.KnownPoints)
			completed := pythonFloat(latest.CompletedPoints)
			point.PlannedPoints = &planned
			point.CompletedPoints = &completed
			point.UnknownStoryPointsCount = latest.UnknownStoryPointsCount
			point.HistoryAvailable = true
		case len(snapshots) > 0:
			first := snapshotMetrics(snapshots[0])
			latest := snapshotMetrics(snapshots[len(snapshots)-1])
			planned := pythonFloat(first.KnownPoints)
			completed := pythonFloat(latest.CompletedPoints)
			point.PlannedPoints = &planned
			point.CompletedPoints = &completed
			point.HistoryAvailable = true
			warning := "该迭代只有旧版汇总快照，不能还原逐事项状态。"
			point.HistoryWarning = &warning
		default:
			point.HistoryAvailable = false
			warning := "缺少迭代快照，速率未知。"
			point.HistoryWarning = &warning
		}
		if point.CompletedPoints != nil {
			velocityValues = append(velocityValues, float64(*point.CompletedPoints))
		}
		if point.HistoryWarning != nil {
			warnings = append(warnings, *point.HistoryWarning)
		}
		points = append(points, point)
	}
	var average *pythonFloat
	if len(velocityValues) > 0 {
		total := 0.0
		for _, value := range velocityValues {
			total += value
		}
		rounded := pythonFloat(roundTo(total/float64(len(velocityValues)), 2))
		average = &rounded
	}
	return VelocityData{
		ProjectID:       projectID,
		Sprints:         points,
		AverageVelocity: average,
		HistoryWarning:  joinedWarnings(warnings),
	}, nil
}

// CumulativeFlowPoint is one day of cumulative flow.
type CumulativeFlowPoint struct {
	Date                    string      `json:"date"`
	Todo                    int         `json:"todo"`
	InProgress              int         `json:"in_progress"`
	Done                    int         `json:"done"`
	TodoPoints              pythonFloat `json:"todo_points"`
	InProgressPoints        pythonFloat `json:"in_progress_points"`
	DonePoints              pythonFloat `json:"done_points"`
	ItemCount               int         `json:"item_count"`
	UnknownStoryPointsCount int         `json:"unknown_story_points_count"`
}

// CumulativeFlowData is the cumulative flow response.
type CumulativeFlowData struct {
	SprintID       string                `json:"sprint_id"`
	SprintName     string                `json:"sprint_name"`
	DataPoints     []CumulativeFlowPoint `json:"data_points"`
	HistoryWarning *string               `json:"history_warning"`
}

// CumulativeFlow ports get_cumulative_flow.
func (s *Store) CumulativeFlow(ctx context.Context, sprintID string) (CumulativeFlowData, error) {
	sprint, snapshots, err := s.sprintAndSnapshots(ctx, sprintID)
	if err != nil {
		return CumulativeFlowData{}, err
	}
	warnings := historyWarnings(snapshots)
	points := []CumulativeFlowPoint{}
	for _, snapshot := range snapshots {
		metrics := snapshotMetrics(snapshot)
		if metrics.CategoryCounts == nil {
			continue
		}
		points = append(points, CumulativeFlowPoint{
			Date:                    snapshot.SnapshotDate.Format("2006-01-02"),
			Todo:                    metrics.CategoryCounts["todo"],
			InProgress:              metrics.CategoryCounts["in_progress"],
			Done:                    metrics.CategoryCounts["done"],
			TodoPoints:              pythonFloat(metrics.CategoryPoints["todo"]),
			InProgressPoints:        pythonFloat(metrics.CategoryPoints["in_progress"]),
			DonePoints:              pythonFloat(metrics.CategoryPoints["done"]),
			ItemCount:               metrics.ItemCount,
			UnknownStoryPointsCount: metrics.UnknownStoryPointsCount,
		})
	}
	if len(snapshots) > 0 && len(points) == 0 {
		warnings = append(warnings, "历史快照没有状态分类明细，无法计算真实累积流量。")
	}
	return CumulativeFlowData{
		SprintID:       sprint.ID,
		SprintName:     sprint.Name,
		DataPoints:     points,
		HistoryWarning: joinedWarnings(warnings),
	}, nil
}
