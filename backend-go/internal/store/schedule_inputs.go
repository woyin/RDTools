package store

// F5 (§4.5): the scheduling inputs and the verified-plan normalisation ported
// from app/ai/schedule_drafts.py. These functions are pure except for the
// loader that reads the project once per suggestion.

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/ai"
)

const (
	// scheduleMaxCandidates bounds the candidate list one suggestion covers.
	scheduleMaxCandidates = 100
	// scheduleDefaultDurationDays is the fallback sprint duration of the prompt.
	scheduleDefaultDurationDays = 14
	// scheduleVelocityWindow is the completed-sprint window of the capacity
	// fallback (Python: get_velocity(limit=5)).
	scheduleVelocityWindow = 5
)

// scheduleDoneStatuses is the done category of work_items/categories.py: an
// item in one of these statuses is no longer schedulable.
var scheduleDoneStatuses = []string{"done", "closed"}

// ScheduleBlocker is one item that still blocks a candidate.
type ScheduleBlocker struct {
	ID          string   `json:"id"`
	Title       string   `json:"title"`
	Status      string   `json:"status"`
	StoryPoints *float64 `json:"story_points"`
}

// ScheduleCandidate is one schedulable work item the prompt may use.
type ScheduleCandidate struct {
	ID          string            `json:"id"`
	Title       string            `json:"title"`
	Status      string            `json:"status"`
	Type        string            `json:"type"`
	Priority    string            `json:"priority"`
	Revision    int               `json:"revision"`
	OwnerID     *string           `json:"owner_id"`
	StoryPoints *float64          `json:"story_points"`
	BlockedBy   []ScheduleBlocker `json:"blocked_by"`
}

// ScheduleExecutor is one project member the model may assign work to.
type ScheduleExecutor struct {
	ID       string         `json:"id"`
	Name     string         `json:"name"`
	Username string         `json:"username"`
	Kind     string         `json:"kind"`
	Capacity map[string]any `json:"capacity"`
}

// ScheduleInputs is everything one suggestion is generated from.
type ScheduleInputs struct {
	Candidates         []ScheduleCandidate
	Executors          []ScheduleExecutor
	CurrentSprintItems []map[string]any
	CapacityPoints     *float64
	CapacitySource     string
	SprintDurationDays int
}

// collectScheduleInputs loads the permission-checked scheduling inputs.
func (s *Store) collectScheduleInputs(
	ctx context.Context, projectID string, sprintID *string, requested *float64,
) (ScheduleInputs, error) {
	if sprintID != nil {
		var owner string
		err := s.pool.QueryRow(ctx, `SELECT project_id::text FROM sprints
			WHERE id = $1::uuid`, *sprintID).Scan(&owner)
		if errors.Is(err, pgx.ErrNoRows) || (err == nil && owner != projectID) {
			return ScheduleInputs{}, aiRefusal(http.StatusUnprocessableEntity,
				"迭代不存在或不属于该项目")
		}
		if err != nil {
			return ScheduleInputs{}, err
		}
	}
	candidates, err := s.scheduleCandidates(ctx, projectID)
	if err != nil {
		return ScheduleInputs{}, err
	}
	executors, err := s.scheduleExecutors(ctx, projectID, sprintID)
	if err != nil {
		return ScheduleInputs{}, err
	}
	items, err := s.scheduleCurrentSprintItems(ctx, sprintID)
	if err != nil {
		return ScheduleInputs{}, err
	}
	capacity, source, err := s.resolveScheduleCapacity(ctx, projectID, requested)
	if err != nil {
		return ScheduleInputs{}, err
	}
	duration, err := s.scheduleSprintDuration(ctx, sprintID)
	if err != nil {
		return ScheduleInputs{}, err
	}
	return ScheduleInputs{
		Candidates: candidates, Executors: executors, CurrentSprintItems: items,
		CapacityPoints: capacity, CapacitySource: source, SprintDurationDays: duration,
	}, nil
}

// scheduleCandidates lists the visible, unfinished backlog in the reference
// order: priority, then newest first.
func (s *Store) scheduleCandidates(
	ctx context.Context, projectID string,
) ([]ScheduleCandidate, error) {
	rows, err := s.pool.Query(ctx, `SELECT w.id::text, w.title, w.status, w.type,
			w.priority, w.revision, w.owner_id::text, w.story_points
		FROM work_items w
		WHERE w.project_id = $1::uuid AND w.status <> ALL($2::text[])
		ORDER BY w.priority ASC, w.created_at DESC
		LIMIT $3`, projectID, scheduleDoneStatuses, scheduleMaxCandidates)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	candidates := []ScheduleCandidate{}
	for rows.Next() {
		candidate := ScheduleCandidate{BlockedBy: []ScheduleBlocker{}}
		if err := rows.Scan(&candidate.ID, &candidate.Title, &candidate.Status,
			&candidate.Type, &candidate.Priority, &candidate.Revision,
			&candidate.OwnerID, &candidate.StoryPoints); err != nil {
			return nil, err
		}
		candidates = append(candidates, candidate)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	if err := s.attachScheduleBlockers(ctx, projectID, candidates); err != nil {
		return nil, err
	}
	return candidates, nil
}

// attachScheduleBlockers fills the still-relevant blocker facts of each
// candidate, so ordering and warnings can be computed locally.
func (s *Store) attachScheduleBlockers(
	ctx context.Context, projectID string, candidates []ScheduleCandidate,
) error {
	if len(candidates) == 0 {
		return nil
	}
	index := make(map[string]int, len(candidates))
	ids := make([]string, 0, len(candidates))
	for position, candidate := range candidates {
		index[candidate.ID] = position
		ids = append(ids, candidate.ID)
	}
	links, err := s.pool.Query(ctx, `SELECT source_id::text, target_id::text, link_type
		FROM work_item_links
		WHERE link_type IN ('blocks', 'blocked_by')
		  AND (target_id = ANY($1::uuid[]) OR source_id = ANY($1::uuid[]))`, ids)
	if err != nil {
		return err
	}
	blockedBy := map[string][]string{}
	for links.Next() {
		var source, target, kind string
		if err := links.Scan(&source, &target, &kind); err != nil {
			links.Close()
			return err
		}
		blocker, blocked := source, target
		if kind == "blocked_by" {
			blocker, blocked = target, source
		}
		if _, ok := index[blocked]; ok {
			blockedBy[blocked] = append(blockedBy[blocked], blocker)
		}
	}
	links.Close()
	if err := links.Err(); err != nil {
		return err
	}
	blockerIDs := []string{}
	seen := map[string]bool{}
	for _, values := range blockedBy {
		for _, id := range values {
			if !seen[id] {
				seen[id] = true
				blockerIDs = append(blockerIDs, id)
			}
		}
	}
	if len(blockerIDs) == 0 {
		return nil
	}
	rows, err := s.pool.Query(ctx, `SELECT id::text, title, status, story_points
		FROM work_items WHERE id = ANY($1::uuid[]) AND project_id = $2::uuid`,
		blockerIDs, projectID)
	if err != nil {
		return err
	}
	defer rows.Close()
	byID := map[string]ScheduleBlocker{}
	for rows.Next() {
		var blocker ScheduleBlocker
		if err := rows.Scan(&blocker.ID, &blocker.Title, &blocker.Status, &blocker.StoryPoints); err != nil {
			return err
		}
		byID[blocker.ID] = blocker
	}
	if err := rows.Err(); err != nil {
		return err
	}
	for _, blocked := range blockedBy {
		_ = blocked
	}
	for id, blockers := range blockedBy {
		position, ok := index[id]
		if !ok {
			continue
		}
		for _, blockerID := range blockers {
			if blocker, found := byID[blockerID]; found {
				candidates[position].BlockedBy = append(candidates[position].BlockedBy, blocker)
			}
		}
	}
	return nil
}

// scheduleExecutors lists the active human and agent members with the capacity
// row that applies to them.
func (s *Store) scheduleExecutors(
	ctx context.Context, projectID string, sprintID *string,
) ([]ScheduleExecutor, error) {
	rows, err := s.pool.Query(ctx, `SELECT u.id::text, COALESCE(u.full_name, ''),
			u.username, u.user_kind
		FROM users u
		WHERE u.id IN (
		  SELECT pm.user_id FROM project_members pm WHERE pm.project_id = $1::uuid
		  UNION SELECT p.owner_id FROM projects p WHERE p.id = $1::uuid)
		  AND u.is_active AND u.user_kind IN ('human', 'agent')
		ORDER BY u.full_name ASC, u.username ASC, u.id ASC`, projectID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	executors := []ScheduleExecutor{}
	for rows.Next() {
		var executor ScheduleExecutor
		if err := rows.Scan(&executor.ID, &executor.Name, &executor.Username, &executor.Kind); err != nil {
			return nil, err
		}
		executors = append(executors, executor)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	capacity, err := s.scheduleCapacityRows(ctx, projectID, sprintID)
	if err != nil {
		return nil, err
	}
	for position := range executors {
		executors[position].Capacity = capacity[executors[position].ID]
	}
	return executors, nil
}

// scheduleCapacityRows maps each user to the sprint-specific capacity row, or
// the project default when no sprint row exists.
func (s *Store) scheduleCapacityRows(
	ctx context.Context, projectID string, sprintID *string,
) (map[string]map[string]any, error) {
	query := `SELECT user_id::text, sprint_id::text, available_hours_per_day,
		capacity_share, unavailable_dates::text, max_review_slots, revision
		FROM executor_capacities WHERE project_id = $1::uuid`
	args := []any{projectID}
	if sprintID != nil {
		query += ` AND (sprint_id = $2::uuid OR sprint_id IS NULL)`
		args = append(args, *sprintID)
	} else {
		query += ` AND sprint_id IS NULL`
	}
	rows, err := s.pool.Query(ctx, query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	byUser := map[string]map[string]any{}
	for rows.Next() {
		var userID string
		var rowSprint *string
		var hours, share *float64
		var unavailable string
		var reviewSlots *int
		var revision int
		if err := rows.Scan(&userID, &rowSprint, &hours, &share, &unavailable,
			&reviewSlots, &revision); err != nil {
			return nil, err
		}
		if _, exists := byUser[userID]; exists && !(sprintID != nil && rowSprint != nil && *rowSprint == *sprintID) {
			continue
		}
		dates := []any{}
		if unavailable != "" {
			if err := json.Unmarshal([]byte(unavailable), &dates); err != nil {
				return nil, err
			}
		}
		byUser[userID] = map[string]any{
			"available_hours_per_day": hours,
			"capacity_share":          share,
			"unavailable_dates":       dates,
			"max_review_slots":        reviewSlots,
			"revision":                revision,
		}
	}
	return byUser, rows.Err()
}

// scheduleCurrentSprintItems lists the items already planned into the sprint.
func (s *Store) scheduleCurrentSprintItems(
	ctx context.Context, sprintID *string,
) ([]map[string]any, error) {
	items := []map[string]any{}
	if sprintID == nil {
		return items, nil
	}
	rows, err := s.pool.Query(ctx, `SELECT si.id::text, w.title, w.status, w.story_points
		FROM sprint_items si
		JOIN work_items w ON w.id = si.work_item_id
		WHERE si.sprint_id = $1::uuid
		ORDER BY si.created_at`, *sprintID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var id, title, itemStatus string
		var storyPoints *float64
		if err := rows.Scan(&id, &title, &itemStatus, &storyPoints); err != nil {
			return nil, err
		}
		items = append(items, map[string]any{
			"id": id, "title": title, "status": itemStatus, "story_points": storyPoints,
		})
	}
	return items, rows.Err()
}

// resolveScheduleCapacity prefers the requested capacity and falls back to the
// completed-sprint velocity average, exactly like the reference route.
func (s *Store) resolveScheduleCapacity(
	ctx context.Context, projectID string, requested *float64,
) (*float64, string, error) {
	if requested != nil {
		return requested, "request", nil
	}
	velocity, err := s.Velocity(ctx, projectID, scheduleVelocityWindow)
	if err != nil {
		return nil, "", err
	}
	if velocity.AverageVelocity == nil {
		return nil, "unknown", nil
	}
	average := float64(*velocity.AverageVelocity)
	return &average, "completed_sprint_velocity", nil
}

// scheduleSprintDuration reads the sprint length for the prompt.
func (s *Store) scheduleSprintDuration(
	ctx context.Context, sprintID *string,
) (int, error) {
	if sprintID == nil {
		return scheduleDefaultDurationDays, nil
	}
	var start, end *time.Time
	err := s.pool.QueryRow(ctx, `SELECT start_date, end_date FROM sprints
		WHERE id = $1::uuid`, *sprintID).Scan(&start, &end)
	if errors.Is(err, pgx.ErrNoRows) {
		return scheduleDefaultDurationDays, nil
	}
	if err != nil {
		return 0, err
	}
	if start == nil || end == nil {
		return scheduleDefaultDurationDays, nil
	}
	days := int(end.Sub(*start).Hours()/24) + 1
	if days < 1 {
		return 1, nil
	}
	return days, nil
}

// normalizeScheduleSuggestion keeps only known items and executors, then
// validates order and capacity. The plan shape and warning texts match the
// Python reference.
func normalizeScheduleSuggestion(raw map[string]any, inputs ScheduleInputs) map[string]any {
	candidateByID := make(map[string]ScheduleCandidate, len(inputs.Candidates))
	for _, candidate := range inputs.Candidates {
		candidateByID[candidate.ID] = candidate
	}
	executorByID := make(map[string]ScheduleExecutor, len(inputs.Executors))
	executorByName := map[string]ScheduleExecutor{}
	for _, executor := range inputs.Executors {
		executorByID[executor.ID] = executor
		for _, name := range []string{executor.Name, executor.Username} {
			if name != "" {
				executorByName[strings.ToLower(name)] = executor
			}
		}
	}
	warnings := []string{}
	if existing, ok := raw["warnings"].([]any); ok {
		for _, value := range existing {
			warnings = append(warnings, fmt.Sprint(value))
		}
	}
	rawAssignments := []any{}
	switch value := raw["assignments"].(type) {
	case []any:
		rawAssignments = value
	default:
		if items, ok := raw["items"].([]any); ok {
			rawAssignments = items
		}
	}
	valid := []map[string]any{}
	needsCorrection := []int{}
	seen := map[string]bool{}
	for position, entry := range rawAssignments {
		normalized, ok := normalizeScheduleAssignment(
			entry, candidateByID, executorByID, executorByName, seen, &warnings)
		if !ok {
			needsCorrection = append(needsCorrection, position)
			continue
		}
		valid = append(valid, normalized)
	}
	ordered := orderScheduleByBlockers(valid, candidateByID, &warnings)
	appendScheduleBlockerWarnings(ordered, candidateByID, &warnings)
	planned, unknown := appendScheduleCapacityWarnings(
		ordered, candidateByID, inputs.CapacityPoints, &warnings)

	plan := map[string]any{}
	for key, value := range raw {
		if key == "items" {
			continue
		}
		plan[key] = value
	}
	assignments := make([]any, 0, len(ordered))
	for _, row := range ordered {
		assignments = append(assignments, row)
	}
	correction := make([]any, 0, len(needsCorrection))
	for _, index := range needsCorrection {
		correction = append(correction, index)
	}
	plan["assignments"] = assignments
	plan["needs_correction"] = correction
	plan["warnings"] = dedupeScheduleWarnings(warnings)
	plan["planning_validation"] = map[string]any{
		"capacity_story_points":      inputs.CapacityPoints,
		"planned_story_points":       planned,
		"unknown_story_points_count": unknown,
	}
	return plan
}

func normalizeScheduleAssignment(
	entry any, candidateByID map[string]ScheduleCandidate,
	executorByID map[string]ScheduleExecutor, executorByName map[string]ScheduleExecutor,
	seen map[string]bool, warnings *[]string,
) (map[string]any, bool) {
	row, ok := entry.(map[string]any)
	if !ok {
		return nil, false
	}
	itemID := scheduleStringValue(row["item_id"])
	if itemID == "" {
		itemID = scheduleStringValue(row["id"])
	}
	candidate, known := candidateByID[itemID]
	if !known || seen[itemID] {
		return nil, false
	}
	seen[itemID] = true
	normalized := map[string]any{}
	for key, value := range row {
		normalized[key] = value
	}
	normalized["item_id"] = itemID
	normalized["title"] = candidate.Title
	normalized["item_type"] = candidate.Type
	normalized["story_points"] = candidate.StoryPoints

	assignee, found := resolveScheduleExecutor(row, executorByID, executorByName)
	if !found {
		normalized["assignee_id"] = nil
		normalized["assignee_name"] = nil
		normalized["assignee_kind"] = nil
		if hasScheduleAssigneeHint(row) {
			*warnings = append(*warnings, fmt.Sprintf(
				"%s 的执行者建议不属于当前项目成员，需人工选择。", candidate.Title))
		}
		return normalized, true
	}
	normalized["assignee_id"] = assignee.ID
	name := assignee.Name
	if name == "" {
		name = assignee.Username
	}
	normalized["assignee_name"] = name
	normalized["assignee_kind"] = assignee.Kind
	return normalized, true
}

func resolveScheduleExecutor(
	row map[string]any, executorByID map[string]ScheduleExecutor,
	executorByName map[string]ScheduleExecutor,
) (ScheduleExecutor, bool) {
	rawAssignee := scheduleStringValue(row["assignee_id"])
	if rawAssignee != "" {
		if executor, ok := executorByID[rawAssignee]; ok {
			return executor, true
		}
		return ScheduleExecutor{}, false
	}
	for _, key := range []string{"assignee", "executor", "suggested_assignee"} {
		name := scheduleStringValue(row[key])
		if name == "" {
			continue
		}
		if executor, ok := executorByName[strings.ToLower(name)]; ok {
			return executor, true
		}
	}
	return ScheduleExecutor{}, false
}

func hasScheduleAssigneeHint(row map[string]any) bool {
	for _, key := range []string{"assignee_id", "assignee", "executor", "suggested_assignee"} {
		if scheduleStringValue(row[key]) != "" {
			return true
		}
	}
	return false
}

// orderScheduleByBlockers emits a blocker-respecting order and reports cycles.
func orderScheduleByBlockers(
	valid []map[string]any, candidateByID map[string]ScheduleCandidate, warnings *[]string,
) []map[string]any {
	if len(valid) == 0 {
		return valid
	}
	byID := make(map[string]map[string]any, len(valid))
	positions := make(map[string]int, len(valid))
	remaining := make([]string, 0, len(valid))
	for position, row := range valid {
		itemID := scheduleStringValue(row["item_id"])
		byID[itemID] = row
		positions[itemID] = position
		remaining = append(remaining, itemID)
	}
	ordered := make([]map[string]any, 0, len(valid))
	for len(remaining) > 0 {
		ready := make([]string, 0, len(remaining))
		for _, itemID := range remaining {
			blocked := false
			for _, blocker := range candidateByID[itemID].BlockedBy {
				for _, other := range remaining {
					if other == blocker.ID {
						blocked = true
						break
					}
				}
				if blocked {
					break
				}
			}
			if !blocked {
				ready = append(ready, itemID)
			}
		}
		if len(ready) == 0 {
			*warnings = append(*warnings, "建议事项之间存在循环依赖，顺序需人工复核。")
			rest := append([]string{}, remaining...)
			sort.SliceStable(rest, func(left, right int) bool {
				return positions[rest[left]] < positions[rest[right]]
			})
			for _, itemID := range rest {
				ordered = append(ordered, byID[itemID])
			}
			break
		}
		sort.SliceStable(ready, func(left, right int) bool {
			return positions[ready[left]] < positions[ready[right]]
		})
		chosen := ready[0]
		ordered = append(ordered, byID[chosen])
		next := make([]string, 0, len(remaining)-1)
		for _, itemID := range remaining {
			if itemID != chosen {
				next = append(next, itemID)
			}
		}
		remaining = next
	}
	changed := false
	for position, row := range ordered {
		if scheduleStringValue(row["item_id"]) != scheduleStringValue(valid[position]["item_id"]) {
			changed = true
			break
		}
	}
	if changed {
		*warnings = append(*warnings, "已按阻塞关系调整了建议顺序。")
	}
	return ordered
}

// appendScheduleBlockerWarnings reports planned items still blocked by work
// outside the suggestion.
func appendScheduleBlockerWarnings(
	ordered []map[string]any, candidateByID map[string]ScheduleCandidate, warnings *[]string,
) {
	selected := map[string]bool{}
	for _, row := range ordered {
		selected[scheduleStringValue(row["item_id"])] = true
	}
	for _, row := range ordered {
		itemID := scheduleStringValue(row["item_id"])
		for _, blocker := range candidateByID[itemID].BlockedBy {
			if blocker.Status == "done" || blocker.Status == "closed" || selected[blocker.ID] {
				continue
			}
			*warnings = append(*warnings, fmt.Sprintf(
				"%s 仍被未排入本建议的事项阻塞。", scheduleStringValue(row["title"])))
		}
	}
}

// appendScheduleCapacityWarnings compares planned points with capacity and
// returns the totals the plan reports.
func appendScheduleCapacityWarnings(
	ordered []map[string]any, candidateByID map[string]ScheduleCandidate,
	capacity *float64, warnings *[]string,
) (float64, int) {
	planned := 0.0
	unknown := 0
	for _, row := range ordered {
		candidate := candidateByID[scheduleStringValue(row["item_id"])]
		if candidate.StoryPoints == nil {
			unknown++
			continue
		}
		planned += *candidate.StoryPoints
	}
	if capacity == nil {
		*warnings = append(*warnings, "迭代故事点容量未知，无法核对建议总点数。")
	} else if planned > *capacity {
		*warnings = append(*warnings, fmt.Sprintf(
			"建议共 %s 点，超过迭代容量 %s 点。",
			formatSchedulePoints(planned), formatSchedulePoints(*capacity)))
	}
	if unknown > 0 {
		*warnings = append(*warnings, fmt.Sprintf(
			"%d 个建议事项未估故事点，未计入容量比较。", unknown))
	}
	return planned, unknown
}

// formatSchedulePoints matches Python's "%g" formatting of story points.
func formatSchedulePoints(value float64) string {
	return strconv.FormatFloat(value, 'g', 6, 64)
}

func dedupeScheduleWarnings(warnings []string) []any {
	seen := map[string]bool{}
	deduped := []any{}
	for _, warning := range warnings {
		if warning == "" || seen[warning] {
			continue
		}
		seen[warning] = true
		deduped = append(deduped, warning)
	}
	return deduped
}

func scheduleStringValue(value any) string {
	if value == nil {
		return ""
	}
	if text, ok := value.(string); ok {
		return text
	}
	return fmt.Sprint(value)
}

// schedulePromptMessages keeps the reviewed prompt inputs of the reference.
func schedulePromptMessages(inputs ScheduleInputs) ([]ai.Message, error) {
	data, err := json.Marshal(map[string]any{
		"candidates":           inputs.Candidates,
		"current_sprint_items": inputs.CurrentSprintItems,
	})
	if err != nil {
		return nil, err
	}
	context, err := json.Marshal(map[string]any{
		"capacity_story_points": inputs.CapacityPoints,
		"capacity_source":       inputs.CapacitySource,
		"sprint_duration_days":  inputs.SprintDurationDays,
		"executors":             inputs.Executors,
	})
	if err != nil {
		return nil, err
	}
	return []ai.Message{
		{Role: "system", Content: scheduleInstructions},
		{Role: "user", Content: string(data)},
		{Role: "user", Content: string(context)},
	}, nil
}

// scheduleStoredPayload builds the persisted row payload: the verified plan,
// the candidate revisions used for drift detection, and the generation marker.
func scheduleStoredPayload(
	plan map[string]any, inputs ScheduleInputs, mode, model string,
) ([]byte, error) {
	versions := make(map[string]int, len(inputs.Candidates))
	for _, candidate := range inputs.Candidates {
		versions[candidate.ID] = candidate.Revision
	}
	items := inputs.CurrentSprintItems
	if items == nil {
		items = []map[string]any{}
	}
	return json.Marshal(map[string]any{
		"plan":                 plan,
		"candidate_versions":   versions,
		"current_sprint_items": items,
		"generation":           map[string]any{"mode": mode, "model": model},
	})
}
