package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"sort"
	"time"

	"github.com/jackc/pgx/v5"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// Lean kanban storage: boards, columns, swimlanes and card moves.
// The reference is app/lean_kanban/service.py.

var (
	// ErrBoardNotFound reports a missing kanban_boards row.
	ErrBoardNotFound = errors.New("board not found")
	// ErrColumnNotFound reports a column outside the board or missing.
	ErrColumnNotFound = errors.New("column not found")
)

// KanbanBoard mirrors one kanban_boards row.
type KanbanBoard struct {
	ID             string
	ProjectID      *string
	Name           string
	Description    *string
	BoardType      string
	IsActive       bool
	ShowCycleTime  bool
	ShowLeadTime   bool
	ShowThroughput bool
	ShowCFD        bool
	CreatedAt      time.Time
	ColumnCount    int
	SwimlaneCount  int
}

// KanbanColumn mirrors one kanban_columns row.
type KanbanColumn struct {
	ID              string
	BoardID         string
	Name            string
	StatusKey       string
	Statuses        []string
	WIPLimit        *int
	Color           *string
	SortOrder       int
	IsDoneColumn    bool
	IsBlockedColumn bool
}

// StatusKeys is the set of statuses the column counts (JR-W01).
func (c KanbanColumn) StatusKeys() []string {
	if len(c.Statuses) > 0 {
		return c.Statuses
	}
	return []string{c.StatusKey}
}

// KanbanSwimlane mirrors one kanban_swimlanes row.
type KanbanSwimlane struct {
	ID               string
	BoardID          string
	Name             string
	Color            *string
	SortOrder        int
	FilterPriority   *string
	FilterType       *string
	FilterAssigneeID *string
}

// KanbanCardMove mirrors one kanban_card_moves row.
type KanbanCardMove struct {
	ID         string
	BoardID    string
	WorkItemID string
	FromColumn *string
	ToColumn   string
	MovedByID  *string
	ActorType  string
	CreatedAt  time.Time
}

const boardColumns = `id::text, project_id::text, name, description, board_type, is_active,
	show_cycle_time, show_lead_time, show_throughput, show_cfd, created_at`

func scanBoard(row pgx.Row) (KanbanBoard, error) {
	var board KanbanBoard
	err := row.Scan(&board.ID, &board.ProjectID, &board.Name, &board.Description, &board.BoardType,
		&board.IsActive, &board.ShowCycleTime, &board.ShowLeadTime, &board.ShowThroughput,
		&board.ShowCFD, &board.CreatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return KanbanBoard{}, ErrBoardNotFound
	}
	return board, err
}

// BoardByID loads one board with its columns and swimlanes.
func (s *Store) BoardByID(ctx context.Context, boardID string) (KanbanBoard, []KanbanColumn, []KanbanSwimlane, error) {
	board, err := scanBoard(s.pool.QueryRow(ctx, `SELECT `+boardColumns+` FROM kanban_boards WHERE id = $1::uuid`, boardID))
	if err != nil {
		return KanbanBoard{}, nil, nil, err
	}
	columns, err := s.BoardColumns(ctx, boardID)
	if err != nil {
		return KanbanBoard{}, nil, nil, err
	}
	swimlanes, err := s.BoardSwimlanes(ctx, boardID)
	if err != nil {
		return KanbanBoard{}, nil, nil, err
	}
	board.ColumnCount = len(columns)
	board.SwimlaneCount = len(swimlanes)
	return board, columns, swimlanes, nil
}

// BoardColumns returns one board's columns ordered by sort_order.
func (s *Store) BoardColumns(ctx context.Context, boardID string) ([]KanbanColumn, error) {
	rows, err := s.pool.Query(ctx, `SELECT id::text, board_id::text, name, status_key, statuses,
		wip_limit, color, sort_order, is_done_column, is_blocked_column
		FROM kanban_columns WHERE board_id = $1::uuid ORDER BY sort_order`, boardID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	columns := []KanbanColumn{}
	for rows.Next() {
		var column KanbanColumn
		var statuses []byte
		if err := rows.Scan(&column.ID, &column.BoardID, &column.Name, &column.StatusKey, &statuses,
			&column.WIPLimit, &column.Color, &column.SortOrder, &column.IsDoneColumn,
			&column.IsBlockedColumn); err != nil {
			return nil, err
		}
		if len(statuses) > 0 {
			if err := json.Unmarshal(statuses, &column.Statuses); err != nil {
				return nil, err
			}
		}
		columns = append(columns, column)
	}
	return columns, rows.Err()
}

// BoardSwimlanes returns one board's swimlanes ordered by sort_order.
func (s *Store) BoardSwimlanes(ctx context.Context, boardID string) ([]KanbanSwimlane, error) {
	rows, err := s.pool.Query(ctx, `SELECT id::text, board_id::text, name, color, sort_order,
		filter_priority, filter_type, filter_assignee_id::text
		FROM kanban_swimlanes WHERE board_id = $1::uuid ORDER BY sort_order`, boardID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	lanes := []KanbanSwimlane{}
	for rows.Next() {
		var lane KanbanSwimlane
		if err := rows.Scan(&lane.ID, &lane.BoardID, &lane.Name, &lane.Color, &lane.SortOrder,
			&lane.FilterPriority, &lane.FilterType, &lane.FilterAssigneeID); err != nil {
			return nil, err
		}
		lanes = append(lanes, lane)
	}
	return lanes, rows.Err()
}

// ListBoards returns boards newest first, optionally scoped to one project.
func (s *Store) ListBoards(ctx context.Context, projectID *string) ([]KanbanBoard, error) {
	query := `SELECT b.id::text, b.project_id::text, b.name, b.description, b.board_type, b.is_active,
		b.show_cycle_time, b.show_lead_time, b.show_throughput, b.show_cfd, b.created_at,
		(SELECT count(*) FROM kanban_columns c WHERE c.board_id = b.id),
		(SELECT count(*) FROM kanban_swimlanes l WHERE l.board_id = b.id)
		FROM kanban_boards b`
	args := []any{}
	if projectID != nil {
		query += ` WHERE b.project_id = $1::uuid`
		args = append(args, *projectID)
	}
	query += ` ORDER BY b.created_at DESC`
	rows, err := s.pool.Query(ctx, query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	boards := []KanbanBoard{}
	for rows.Next() {
		var board KanbanBoard
		if err := rows.Scan(&board.ID, &board.ProjectID, &board.Name, &board.Description, &board.BoardType,
			&board.IsActive, &board.ShowCycleTime, &board.ShowLeadTime, &board.ShowThroughput,
			&board.ShowCFD, &board.CreatedAt, &board.ColumnCount, &board.SwimlaneCount); err != nil {
			return nil, err
		}
		boards = append(boards, board)
	}
	return boards, rows.Err()
}

// KanbanColumnInput carries one column create payload.
type KanbanColumnInput struct {
	Name            string
	StatusKey       string
	Statuses        []string
	WIPLimit        *int
	Color           *string
	SortOrder       *int
	IsDoneColumn    bool
	IsBlockedColumn bool
}

// KanbanSwimlaneInput carries one swimlane create payload.
type KanbanSwimlaneInput struct {
	Name             string
	Color            *string
	SortOrder        *int
	FilterPriority   *string
	FilterType       *string
	FilterAssigneeID *string
}

// KanbanBoardInput carries one board create payload.
type KanbanBoardInput struct {
	ProjectID      *string
	Name           string
	Description    *string
	BoardType      string
	ShowCycleTime  bool
	ShowLeadTime   bool
	ShowThroughput bool
	ShowCFD        bool
	Columns        []KanbanColumnInput
	Swimlanes      []KanbanSwimlaneInput
}

func statusesInCategory(category string) []string {
	statuses := []string{}
	for status, own := range builtInStatusCategories {
		if own == category {
			statuses = append(statuses, status)
		}
	}
	sort.Strings(statuses)
	return statuses
}

// DefaultColumns ports lean_kanban.service._default_columns.
func DefaultColumns() []KanbanColumnInput {
	zore := func(value int) *int { return &value }
	return []KanbanColumnInput{
		{Name: "待处理", StatusKey: "needs_triage", Statuses: statusesInCategory("todo"), SortOrder: zore(0)},
		{Name: "进行中", StatusKey: "in_progress", Statuses: []string{"in_progress"}, WIPLimit: zore(5), SortOrder: zore(1)},
		{Name: "待验证", StatusKey: "needs_validation", Statuses: []string{"needs_validation"}, WIPLimit: zore(3), SortOrder: zore(2)},
		{Name: "完成", StatusKey: "done", Statuses: statusesInCategory("done"), SortOrder: zore(3), IsDoneColumn: true},
	}
}

// CreateBoard ports lean_kanban.service.create_board.
func (s *Store) CreateBoard(ctx context.Context, input KanbanBoardInput) (KanbanBoard, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return KanbanBoard{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	board, err := scanBoard(tx.QueryRow(ctx,
		`INSERT INTO kanban_boards (id, project_id, name, description, board_type, is_active,
		 show_cycle_time, show_lead_time, show_throughput, show_cfd)
		 VALUES (gen_random_uuid(), $1::uuid, $2, $3, $4, true, $5, $6, $7, $8)
		 RETURNING `+boardColumns,
		input.ProjectID, input.Name, input.Description, input.BoardType,
		input.ShowCycleTime, input.ShowLeadTime, input.ShowThroughput, input.ShowCFD))
	if err != nil {
		return KanbanBoard{}, err
	}
	columns := input.Columns
	if len(columns) == 0 {
		columns = DefaultColumns()
	}
	for index, column := range columns {
		sortOrder := index
		if column.SortOrder != nil && *column.SortOrder != 0 {
			sortOrder = *column.SortOrder
		}
		if _, err := tx.Exec(ctx,
			`INSERT INTO kanban_columns (id, board_id, name, status_key, statuses, wip_limit, color,
			 sort_order, is_done_column, is_blocked_column)
			 VALUES (gen_random_uuid(), $1::uuid, $2, $3, $4, $5, $6, $7, $8, $9)`,
			board.ID, column.Name, column.StatusKey, encodeStatuses(column.Statuses),
			column.WIPLimit, column.Color, sortOrder, column.IsDoneColumn, column.IsBlockedColumn); err != nil {
			return KanbanBoard{}, err
		}
	}
	for index, lane := range input.Swimlanes {
		sortOrder := index
		if lane.SortOrder != nil && *lane.SortOrder != 0 {
			sortOrder = *lane.SortOrder
		}
		if _, err := tx.Exec(ctx,
			`INSERT INTO kanban_swimlanes (id, board_id, name, color, sort_order, filter_priority,
			 filter_type, filter_assignee_id)
			 VALUES (gen_random_uuid(), $1::uuid, $2, $3, $4, $5, $6, $7::uuid)`,
			board.ID, lane.Name, lane.Color, sortOrder, lane.FilterPriority, lane.FilterType,
			lane.FilterAssigneeID); err != nil {
			return KanbanBoard{}, err
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return KanbanBoard{}, err
	}
	return board, nil
}

func encodeStatuses(statuses []string) any {
	if len(statuses) == 0 {
		return nil
	}
	return EncodingStatusList(statuses)
}

// EncodingStatusList renders a status list the way Python's json.dumps does
// (a space after each comma), so a stored column reads back byte-identically.
func EncodingStatusList(statuses []string) string {
	out := "["
	for index, status := range statuses {
		if index > 0 {
			out += ", "
		}
		encoded, err := json.Marshal(status)
		if err != nil {
			continue
		}
		out += string(encoded)
	}
	return out + "]"
}

// UpdateBoard ports lean_kanban.service.update_board.
func (s *Store) UpdateBoard(ctx context.Context, boardID string, fields map[string]any) (KanbanBoard, error) {
	if len(fields) > 0 {
		assignments := []string{}
		args := []any{boardID}
		for _, name := range sortedKeys(fields) {
			args = append(args, fields[name])
			assignments = append(assignments, fmt.Sprintf("%s = $%d", name, len(args)))
		}
		if _, err := s.pool.Exec(ctx,
			`UPDATE kanban_boards SET `+joinComma(assignments)+`, updated_at = now() WHERE id = $1::uuid`, args...); err != nil {
			return KanbanBoard{}, err
		}
	}
	board, _, _, err := s.BoardByID(ctx, boardID)
	return board, err
}

// DeleteBoard removes a board with its columns, swimlanes and card-move
// history, matching the reference's cascade after T16.
func (s *Store) DeleteBoard(ctx context.Context, boardID string) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if _, err := tx.Exec(ctx, `DELETE FROM kanban_card_moves WHERE board_id = $1::uuid`, boardID); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `DELETE FROM kanban_columns WHERE board_id = $1::uuid`, boardID); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `DELETE FROM kanban_swimlanes WHERE board_id = $1::uuid`, boardID); err != nil {
		return err
	}
	tag, err := tx.Exec(ctx, `DELETE FROM kanban_boards WHERE id = $1::uuid`, boardID)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return ErrBoardNotFound
	}
	return tx.Commit(ctx)
}

// AddColumn ports lean_kanban.service.add_column.
func (s *Store) AddColumn(ctx context.Context, boardID string, column KanbanColumnInput) (KanbanColumn, error) {
	sortOrder := 0
	if column.SortOrder != nil {
		sortOrder = *column.SortOrder
	}
	var stored KanbanColumn
	var statuses []byte
	err := s.pool.QueryRow(ctx,
		`INSERT INTO kanban_columns (id, board_id, name, status_key, statuses, wip_limit, color,
		 sort_order, is_done_column, is_blocked_column)
		 VALUES (gen_random_uuid(), $1::uuid, $2, $3, $4, $5, $6, $7, $8, $9)
		 RETURNING id::text, board_id::text, name, status_key, statuses, wip_limit, color,
		 sort_order, is_done_column, is_blocked_column`,
		boardID, column.Name, column.StatusKey, encodeStatuses(column.Statuses), column.WIPLimit,
		column.Color, sortOrder, column.IsDoneColumn, column.IsBlockedColumn).Scan(
		&stored.ID, &stored.BoardID, &stored.Name, &stored.StatusKey, &statuses, &stored.WIPLimit,
		&stored.Color, &stored.SortOrder, &stored.IsDoneColumn, &stored.IsBlockedColumn)
	if err != nil {
		return KanbanColumn{}, err
	}
	if len(statuses) > 0 {
		if err := json.Unmarshal(statuses, &stored.Statuses); err != nil {
			return KanbanColumn{}, err
		}
	}
	return stored, nil
}

// ColumnByID loads one column of a board.
func (s *Store) ColumnByID(ctx context.Context, boardID, columnID string) (KanbanColumn, error) {
	var column KanbanColumn
	var statuses []byte
	err := s.pool.QueryRow(ctx,
		`SELECT id::text, board_id::text, name, status_key, statuses, wip_limit, color,
		 sort_order, is_done_column, is_blocked_column FROM kanban_columns
		 WHERE id = $1::uuid AND board_id = $2::uuid`, columnID, boardID).Scan(
		&column.ID, &column.BoardID, &column.Name, &column.StatusKey, &statuses, &column.WIPLimit,
		&column.Color, &column.SortOrder, &column.IsDoneColumn, &column.IsBlockedColumn)
	if errors.Is(err, pgx.ErrNoRows) {
		return KanbanColumn{}, ErrColumnNotFound
	}
	if err != nil {
		return KanbanColumn{}, err
	}
	if len(statuses) > 0 {
		if err := json.Unmarshal(statuses, &column.Statuses); err != nil {
			return KanbanColumn{}, err
		}
	}
	return column, nil
}

// UpdateColumn ports lean_kanban.service.update_column.
func (s *Store) UpdateColumn(ctx context.Context, columnID string, fields map[string]any) error {
	if len(fields) == 0 {
		return nil
	}
	assignments := []string{}
	args := []any{columnID}
	for _, name := range sortedKeys(fields) {
		args = append(args, fields[name])
		assignments = append(assignments, fmt.Sprintf("%s = $%d", name, len(args)))
	}
	_, err := s.pool.Exec(ctx,
		`UPDATE kanban_columns SET `+joinComma(assignments)+`, updated_at = now() WHERE id = $1::uuid`, args...)
	return err
}

// DeleteColumn removes one column of a board.
func (s *Store) DeleteColumn(ctx context.Context, boardID, columnID string) error {
	tag, err := s.pool.Exec(ctx,
		`DELETE FROM kanban_columns WHERE id = $1::uuid AND board_id = $2::uuid`, columnID, boardID)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return ErrColumnNotFound
	}
	return nil
}

func sortedKeys(fields map[string]any) []string {
	keys := make([]string, 0, len(fields))
	for key := range fields {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	return keys
}

func joinComma(values []string) string {
	out := ""
	for index, value := range values {
		if index > 0 {
			out += ", "
		}
		out += value
	}
	return out
}

// EnsureStatusActive exposes the S3 status-activation rule so board columns
// reject inactive statuses the same way work-item writes do.
func (s *Store) EnsureStatusActive(ctx context.Context, projectID *string, key string) error {
	return s.ensureStatusActive(ctx, s.pool, projectID, key)
}

// BoardItems returns the board project's items in table order, matching the
// reference query (no ORDER BY).
func (s *Store) BoardItems(ctx context.Context, projectID string) ([]WorkItem, error) {
	rows, err := s.pool.Query(ctx, workItemSelect+` WHERE w.project_id = $1::uuid`, projectID)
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

func containsStatus(keys []string, wanted string) bool {
	for _, key := range keys {
		if key == wanted {
			return true
		}
	}
	return false
}

// MoveCard ports lean_kanban.service.move_card: the target column narrows the
// allowed transitions down to exactly one status, then the S3 rules apply.
func (s *Store) MoveCard(
	ctx context.Context, p authz.Principal, actorType, boardID, workItemID, toColumn string,
) (string, string, error) {
	board, columns, _, err := s.BoardByID(ctx, boardID)
	if err != nil {
		return "", "", err
	}
	item, err := s.WorkItemByID(ctx, workItemID)
	if errors.Is(err, ErrNotFound) {
		return "", "", ErrWorkItemNotFound
	}
	if err != nil {
		return "", "", err
	}
	if board.ProjectID == nil || item.ProjectID == nil || *item.ProjectID != *board.ProjectID {
		return "", "", ErrWorkItemNotOnBoard
	}
	var target *KanbanColumn
	for index := range columns {
		column := columns[index]
		if column.ID == toColumn || column.StatusKey == toColumn || containsStatus(column.StatusKeys(), toColumn) {
			target = &columns[index]
			break
		}
	}
	candidates := []string{toColumn}
	if target != nil {
		candidates = target.StatusKeys()
	}
	transitions, err := s.AllowedTransitions(ctx, p.UserID, p.IsAdmin, item)
	if err != nil {
		return "", "", err
	}
	targets := []string{}
	for _, transition := range transitions {
		if containsStatus(candidates, transition.ToStatus) {
			targets = append(targets, transition.ToStatus)
		}
	}
	switch len(targets) {
	case 0:
		return "", "", rankRejected("当前状态不能流转到目标看板列")
	case 1:
	default:
		return "", "", rankRejected("目标看板列包含多个可选状态，请直接传入状态 key")
	}
	fromStatus := item.Status
	toColumnKey := targets[0]
	if target != nil {
		toColumnKey = target.StatusKey
	}
	// The reference keeps the status change and the card record in one
	// transaction, so a failed move leaves the item untouched.
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return "", "", err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if _, err := s.transitionWorkItemTx(ctx, tx, p.UserID, p.IsAdmin, workItemID, targets[0], nil, "kanban"); err != nil {
		return "", "", s.finishRejection(ctx, tx, err)
	}
	if _, err := tx.Exec(ctx,
		`INSERT INTO kanban_card_moves (id, board_id, work_item_id, from_column, to_column,
		 moved_by_id, actor_type) VALUES (gen_random_uuid(), $1::uuid, $2::uuid, $3, $4, $5::uuid, $6)`,
		boardID, workItemID, fromStatus, toColumnKey, p.UserID, actorType); err != nil {
		return "", "", err
	}
	if err := tx.Commit(ctx); err != nil {
		return "", "", err
	}
	return fromStatus, targets[0], nil
}

var (
	// ErrWorkItemNotFound reports a card that no longer exists.
	ErrWorkItemNotFound = errors.New("work item not found")
	// ErrWorkItemNotOnBoard reports a card from another project.
	ErrWorkItemNotOnBoard = errors.New("work item is not on this board")
)

// KanbanMetrics carries the lean metrics one board reports.
type KanbanMetrics struct {
	AvgCycleTimeDays      float64
	AvgLeadTimeDays       float64
	ThroughputItems       int
	CycleTimeDistribution []float64
	LeadTimeDistribution  []float64
	CFDData               map[string]map[string]int
	TotalMoves            int
}

// BoardMetrics ports lean_kanban.service.board_metrics. The reference accepts
// a day window but never filters by it, so neither does this port.
func (s *Store) BoardMetrics(ctx context.Context, boardID string) (KanbanMetrics, error) {
	_, columns, _, err := s.BoardByID(ctx, boardID)
	if err != nil {
		return KanbanMetrics{}, err
	}
	rows, err := s.pool.Query(ctx,
		`SELECT id::text, board_id::text, work_item_id::text, from_column, to_column,
		 moved_by_id::text, actor_type, created_at FROM kanban_card_moves
		 WHERE board_id = $1::uuid ORDER BY created_at`, boardID)
	if err != nil {
		return KanbanMetrics{}, err
	}
	defer rows.Close()
	moves := []KanbanCardMove{}
	for rows.Next() {
		var move KanbanCardMove
		if err := rows.Scan(&move.ID, &move.BoardID, &move.WorkItemID, &move.FromColumn,
			&move.ToColumn, &move.MovedByID, &move.ActorType, &move.CreatedAt); err != nil {
			return KanbanMetrics{}, err
		}
		moves = append(moves, move)
	}
	if err := rows.Err(); err != nil {
		return KanbanMetrics{}, err
	}
	doneColumns := map[string]bool{}
	for _, column := range columns {
		if column.IsDoneColumn {
			doneColumns[column.StatusKey] = true
		}
	}
	throughput := 0
	for _, move := range moves {
		if doneColumns[move.ToColumn] {
			throughput++
		}
	}
	firstDone := firstMoveTimes(moves, doneColumns)
	firstProgress := firstMoveTimes(moves, map[string]bool{"in_progress": true})
	firstMove := firstMoveTimes(moves, nil)
	cycleTimes := durationsDays(firstDone, firstProgress)
	leadTimes := durationsDays(firstDone, firstMove)
	return KanbanMetrics{
		AvgCycleTimeDays:      averageRounded(cycleTimes),
		AvgLeadTimeDays:       averageRounded(leadTimes),
		ThroughputItems:       throughput,
		CycleTimeDistribution: sortedFloatCopy(cycleTimes),
		LeadTimeDistribution:  sortedFloatCopy(leadTimes),
		CFDData:               buildCFDData(moves),
		TotalMoves:            len(moves),
	}, nil
}

func firstMoveTimes(moves []KanbanCardMove, targetColumns map[string]bool) map[string]time.Time {
	first := map[string]time.Time{}
	for _, move := range moves {
		if _, seen := first[move.WorkItemID]; seen {
			continue
		}
		if targetColumns != nil && !targetColumns[move.ToColumn] {
			continue
		}
		first[move.WorkItemID] = move.CreatedAt
	}
	return first
}

func durationsDays(endByItem, startByItem map[string]time.Time) []float64 {
	durations := []float64{}
	for workItemID, end := range endByItem {
		start, ok := startByItem[workItemID]
		if !ok || start.IsZero() || end.IsZero() {
			continue
		}
		durations = append(durations, round1(end.Sub(start).Seconds()/86400))
	}
	return durations
}

func round1(value float64) float64 {
	return math.Round(value*10) / 10
}

func averageRounded(values []float64) float64 {
	if len(values) == 0 {
		return 0
	}
	total := 0.0
	for _, value := range values {
		total += value
	}
	return round1(total / float64(len(values)))
}

func sortedFloatCopy(values []float64) []float64 {
	out := append([]float64{}, values...)
	sort.Float64s(out)
	return out
}

func buildCFDData(moves []KanbanCardMove) map[string]map[string]int {
	data := map[string]map[string]int{}
	for _, move := range moves {
		if move.CreatedAt.IsZero() {
			continue
		}
		day := move.CreatedAt.Format("2006-01-02")
		if data[day] == nil {
			data[day] = map[string]int{}
		}
		data[day][move.ToColumn]++
	}
	return data
}
