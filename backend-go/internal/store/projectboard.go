package store

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// Project board (GET /work-items/board) ports get_project_board: the active
// sprint's items when one runs, otherwise the project backlog.
type BoardColumnData struct {
	Key      string
	Label    string
	Statuses []string
	WIPLimit *int
}

// BoardStatusRef is one status the board does not map to a column.
type BoardStatusRef struct {
	Key  string `json:"key"`
	Name string `json:"name"`
}

// ProjectBoard is the assembled board payload.
type ProjectBoard struct {
	ProjectID  string
	ProjectKey string
	Mode       string
	SprintID   *string
	SprintName *string
	Columns    []BoardColumnData
	Unmapped   []BoardStatusRef
	Items      []WorkItem
	EpicTitles map[string]string
	Users      map[string]string
}

var sprintBucketStatuses = map[string][]string{
	"todo":        {"needs_triage", "needs_review", "ready_for_planning"},
	"in_progress": {"in_progress"},
	"in_review":   {"needs_validation"},
	"done":        {"done", "closed"},
}

var sprintBucketLabels = map[string]string{
	"todo":        "待办",
	"in_progress": "进行中",
	"in_review":   "评审中",
	"done":        "已完成",
}

var defaultWIPLimits = map[string]int{
	"needs_triage":       20,
	"needs_review":       15,
	"ready_for_planning": 20,
	"in_progress":        10,
	"needs_validation":   8,
}

// systemStatusDefinitions mirrors SYSTEM_STATUS_DEFINITIONS: the fallback rows
// a migration-created project always has.
var systemStatusDefinitions = []struct {
	Key      string
	Name     string
	Category string
	Position int
}{
	{"needs_triage", "待整理", "todo", 10},
	{"needs_review", "待评审", "todo", 20},
	{"ready_for_planning", "待排期", "todo", 30},
	{"in_progress", "进行中", "in_progress", 40},
	{"needs_validation", "待验证", "in_progress", 50},
	{"done", "已完成", "done", 60},
	{"closed", "已关闭", "done", 70},
}

var boardColumnBucketKeys = map[string]string{
	"needs_triage":     "todo",
	"in_progress":      "in_progress",
	"needs_validation": "in_review",
	"done":             "done",
}

// ProjectBoard ports the /work-items/board handler.
func (s *Store) ProjectBoard(
	ctx context.Context, p authz.Principal, projectKey, view string,
) (ProjectBoard, error) {
	var projectID string
	err := s.pool.QueryRow(ctx, `SELECT id::text FROM projects WHERE key = $1`, projectKey).Scan(&projectID)
	if errors.Is(err, pgx.ErrNoRows) {
		return ProjectBoard{}, RuleError{Status: 404, Detail: "未找到项目 " + projectKey}
	}
	if err != nil {
		return ProjectBoard{}, err
	}
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &projectID, authz.ResourceWorkItems, authz.ActionView); err != nil {
		return ProjectBoard{}, err
	}
	board := ProjectBoard{ProjectID: projectID, ProjectKey: projectKey, Users: map[string]string{},
		EpicTitles: map[string]string{}}

	if view == "auto" {
		var sprintID, sprintName string
		err := s.pool.QueryRow(ctx, `SELECT id::text, name FROM sprints WHERE project_id = $1::uuid
			AND status = $2 ORDER BY created_at DESC, id DESC LIMIT 1`, projectID, SprintActive).Scan(&sprintID, &sprintName)
		if err != nil && !errors.Is(err, pgx.ErrNoRows) {
			return ProjectBoard{}, err
		}
		if err == nil {
			board.SprintID = &sprintID
			board.SprintName = &sprintName
		}
	}

	var items []WorkItem
	if board.SprintID != nil {
		board.Mode = "sprint"
		items, err = s.queryBoardItems(ctx, workItemSelect+
			` JOIN sprint_items si ON si.work_item_id = w.id WHERE si.sprint_id = $1::uuid
			ORDER BY w.rank ASC NULLS LAST, w.created_at ASC`, *board.SprintID)
	} else {
		board.Mode = "backlog"
		items, err = s.queryBoardItems(ctx, workItemSelect+
			` WHERE w.project_id = $1::uuid AND w.status NOT IN ('done', 'closed')
			AND w.id NOT IN (SELECT si.work_item_id FROM sprint_items si
			  JOIN sprints sp ON sp.id = si.sprint_id
			  WHERE sp.project_id = $1::uuid AND sp.status IN ('planning', 'active'))
			ORDER BY w.rank ASC NULLS LAST, w.created_at ASC`, projectID)
	}
	if err != nil {
		return ProjectBoard{}, err
	}
	board.Items = items

	columns, err := s.boardColumns(ctx, projectID)
	if err != nil {
		return ProjectBoard{}, err
	}
	board.Columns = columns
	mapped := map[string]bool{}
	for _, column := range columns {
		for _, status := range column.Statuses {
			mapped[status] = true
		}
	}
	unmapped, err := s.unmappedBoardStatuses(ctx, projectID, mapped)
	if err != nil {
		return ProjectBoard{}, err
	}
	board.Unmapped = unmapped

	parentIDs := []string{}
	ownerIDs := []string{}
	for _, item := range items {
		if item.ParentID != nil {
			parentIDs = append(parentIDs, *item.ParentID)
		}
		if item.OwnerID != nil {
			ownerIDs = append(ownerIDs, *item.OwnerID)
		}
	}
	if len(parentIDs) > 0 {
		rows, err := s.pool.Query(ctx, `SELECT id::text, title FROM work_items
			WHERE id = ANY($1::uuid[]) AND type = 'epic'`, parentIDs)
		if err != nil {
			return ProjectBoard{}, err
		}
		for rows.Next() {
			var id, title string
			if err := rows.Scan(&id, &title); err != nil {
				rows.Close()
				return ProjectBoard{}, err
			}
			board.EpicTitles[id] = title
		}
		rows.Close()
	}
	if len(ownerIDs) > 0 {
		rows, err := s.pool.Query(ctx, `SELECT id::text, username FROM users WHERE id = ANY($1::uuid[])`, ownerIDs)
		if err != nil {
			return ProjectBoard{}, err
		}
		for rows.Next() {
			var id, username string
			if err := rows.Scan(&id, &username); err != nil {
				rows.Close()
				return ProjectBoard{}, err
			}
			board.Users[id] = username
		}
		rows.Close()
	}
	return board, nil
}

func (s *Store) queryBoardItems(ctx context.Context, query string, args ...any) ([]WorkItem, error) {
	rows, err := s.pool.Query(ctx, query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := []WorkItem{}
	for rows.Next() {
		item, err := scanWorkItemRow(rows)
		if err != nil {
			return nil, err
		}
		items = append(items, item)
	}
	return items, rows.Err()
}

// boardColumns reads the project's active board columns, falling back to the
// four historical buckets when nothing is configured.
func (s *Store) boardColumns(ctx context.Context, projectID string) ([]BoardColumnData, error) {
	var boardID string
	err := s.pool.QueryRow(ctx, `SELECT id::text FROM kanban_boards WHERE project_id = $1::uuid
		AND is_active ORDER BY created_at, id LIMIT 1`, projectID).Scan(&boardID)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return nil, err
	}
	columns := []BoardColumnData{}
	if err == nil {
		rows, err := s.pool.Query(ctx, `SELECT id::text, name, status_key, statuses, wip_limit
			FROM kanban_columns WHERE board_id = $1::uuid ORDER BY sort_order, created_at`, boardID)
		if err != nil {
			return nil, err
		}
		for rows.Next() {
			var id, name, statusKey string
			var statuses []string
			var wipLimit *int
			if err := rows.Scan(&id, &name, &statusKey, &statuses, &wipLimit); err != nil {
				rows.Close()
				return nil, err
			}
			columnStatuses := statuses
			if len(columnStatuses) == 0 {
				columnStatuses = []string{statusKey}
			}
			key := boardColumnBucketKeys[statusKey]
			if key == "" {
				key = id
			}
			columns = append(columns, BoardColumnData{
				Key: key, Label: name, Statuses: columnStatuses, WIPLimit: wipLimit,
			})
		}
		rows.Close()
		if err := rows.Err(); err != nil {
			return nil, err
		}
	}
	if len(columns) > 0 {
		return columns, nil
	}
	for _, bucket := range []string{"todo", "in_progress", "in_review", "done"} {
		statuses := sprintBucketStatuses[bucket]
		limit := 0
		for _, status := range statuses {
			if value := defaultWIPLimits[status]; value > limit {
				limit = value
			}
		}
		column := BoardColumnData{Key: bucket, Label: sprintBucketLabels[bucket], Statuses: statuses}
		if limit > 0 {
			column.WIPLimit = &limit
		}
		columns = append(columns, column)
	}
	return columns, nil
}

// unmappedBoardStatuses lists the project's active statuses without a column.
func (s *Store) unmappedBoardStatuses(ctx context.Context, projectID string, mapped map[string]bool) ([]BoardStatusRef, error) {
	rows, err := s.pool.Query(ctx, `SELECT key, name, is_active FROM workflow_statuses
		WHERE project_id = $1::uuid ORDER BY position, key`, projectID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	rowsOut := []struct {
		Key      string
		Name     string
		IsActive bool
	}{}
	present := map[string]bool{}
	for rows.Next() {
		var key, name string
		var active bool
		if err := rows.Scan(&key, &name, &active); err != nil {
			return nil, err
		}
		rowsOut = append(rowsOut, struct {
			Key      string
			Name     string
			IsActive bool
		}{key, name, active})
		present[key] = true
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	for _, definition := range systemStatusDefinitions {
		if !present[definition.Key] {
			rowsOut = append(rowsOut, struct {
				Key      string
				Name     string
				IsActive bool
			}{definition.Key, definition.Name, true})
		}
	}
	unmapped := []BoardStatusRef{}
	for _, status := range rowsOut {
		if status.IsActive && !mapped[status.Key] {
			unmapped = append(unmapped, BoardStatusRef{Key: status.Key, Name: status.Name})
		}
	}
	return unmapped, nil
}
