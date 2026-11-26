package api

import (
	"encoding/json"
	"errors"
	"net/http"
	"strconv"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// Lean kanban endpoints. The reference is app/lean_kanban/router.py.

type kanbanBoardSummary struct {
	ID             string  `json:"id"`
	Name           string  `json:"name"`
	Description    *string `json:"description"`
	BoardType      string  `json:"board_type"`
	IsActive       bool    `json:"is_active"`
	ProjectID      *string `json:"project_id"`
	ColumnCount    int     `json:"column_count"`
	SwimlaneCount  int     `json:"swimlane_count"`
	ShowCycleTime  bool    `json:"show_cycle_time"`
	ShowLeadTime   bool    `json:"show_lead_time"`
	ShowThroughput bool    `json:"show_throughput"`
	ShowCFD        bool    `json:"show_cfd"`
}

type kanbanColumnResponse struct {
	ID              string   `json:"id"`
	Name            string   `json:"name"`
	StatusKey       string   `json:"status_key"`
	Statuses        []string `json:"statuses"`
	WIPLimit        *int     `json:"wip_limit"`
	Color           *string  `json:"color"`
	SortOrder       int      `json:"sort_order"`
	IsDoneColumn    bool     `json:"is_done_column"`
	IsBlockedColumn bool     `json:"is_blocked_column"`
	CurrentWIP      int      `json:"current_wip"`
	WIPExceeded     bool     `json:"wip_exceeded"`
}

type kanbanSwimlaneResponse struct {
	ID               string  `json:"id"`
	Name             string  `json:"name"`
	Color            *string `json:"color"`
	SortOrder        int     `json:"sort_order"`
	FilterPriority   *string `json:"filter_priority"`
	FilterType       *string `json:"filter_type"`
	FilterAssigneeID *string `json:"filter_assignee_id"`
}

type kanbanItemResponse struct {
	ID        string  `json:"id"`
	Title     string  `json:"title"`
	Status    string  `json:"status"`
	Priority  *string `json:"priority"`
	Type      string  `json:"type"`
	OwnerID   *string `json:"owner_id"`
	CreatedAt *string `json:"created_at"`
	UpdatedAt *string `json:"updated_at"`
}

type kanbanBoardDetail struct {
	kanbanBoardSummary
	Columns   []kanbanColumnResponse   `json:"columns"`
	Swimlanes []kanbanSwimlaneResponse `json:"swimlanes"`
	Items     []kanbanItemResponse     `json:"items"`
}

type kanbanBoardRef struct {
	ID   string `json:"id"`
	Name string `json:"name"`
}

type kanbanColumnRef struct {
	ID   string `json:"id"`
	Name string `json:"name"`
}

type kanbanColumnID struct {
	ID string `json:"id"`
}

type kanbanMoveResponse struct {
	WorkItemID string `json:"work_item_id"`
	From       string `json:"from"`
	To         string `json:"to"`
}

type kanbanMetricsResponse struct {
	BoardID               string                    `json:"board_id"`
	AvgCycleTimeDays      float64                   `json:"avg_cycle_time_days"`
	AvgLeadTimeDays       float64                   `json:"avg_lead_time_days"`
	ThroughputItems       int                       `json:"throughput_items"`
	CycleTimeDistribution []float64                 `json:"cycle_time_distribution"`
	LeadTimeDistribution  []float64                 `json:"lead_time_distribution"`
	CFDData               map[string]map[string]int `json:"cfd_data"`
	TotalMoves            int                       `json:"total_moves"`
}

func toBoardSummary(board store.KanbanBoard) kanbanBoardSummary {
	return kanbanBoardSummary{
		ID: board.ID, Name: board.Name, Description: board.Description,
		BoardType: board.BoardType, IsActive: board.IsActive, ProjectID: board.ProjectID,
		ColumnCount: board.ColumnCount, SwimlaneCount: board.SwimlaneCount,
		ShowCycleTime: board.ShowCycleTime, ShowLeadTime: board.ShowLeadTime,
		ShowThroughput: board.ShowThroughput, ShowCFD: board.ShowCFD,
	}
}

// columnWIP counts the items one column holds, by its status keys.
func columnWIP(column store.KanbanColumn, items []store.WorkItem) int {
	keys := column.StatusKeys()
	count := 0
	for _, item := range items {
		for _, key := range keys {
			if item.Status == key {
				count++
				break
			}
		}
	}
	return count
}

func toColumnResponse(column store.KanbanColumn, wip int) kanbanColumnResponse {
	statuses := column.StatusKeys()
	exceeded := column.WIPLimit != nil && wip > *column.WIPLimit
	return kanbanColumnResponse{
		ID: column.ID, Name: column.Name, StatusKey: column.StatusKey, Statuses: statuses,
		WIPLimit: column.WIPLimit, Color: column.Color, SortOrder: column.SortOrder,
		IsDoneColumn: column.IsDoneColumn, IsBlockedColumn: column.IsBlockedColumn,
		CurrentWIP: wip, WIPExceeded: exceeded,
	}
}

func toSwimlaneResponse(lane store.KanbanSwimlane) kanbanSwimlaneResponse {
	return kanbanSwimlaneResponse{
		ID: lane.ID, Name: lane.Name, Color: lane.Color, SortOrder: lane.SortOrder,
		FilterPriority: lane.FilterPriority, FilterType: lane.FilterType,
		FilterAssigneeID: lane.FilterAssigneeID,
	}
}

func toKanbanItemResponse(item store.WorkItem) kanbanItemResponse {
	response := kanbanItemResponse{
		ID: item.ID, Title: item.Title, Status: item.Status, Type: item.Type, OwnerID: item.OwnerID,
	}
	priority := item.Priority
	response.Priority = &priority
	created := pythonDateTime(item.CreatedAt)
	updated := pythonDateTime(item.UpdatedAt)
	response.CreatedAt = &created
	response.UpdatedAt = &updated
	return response
}

// authorizeKanbanProject ports lean_kanban.service.authorize_project: a
// project-less board skips the check entirely.
func (s *Server) authorizeKanbanProject(
	w http.ResponseWriter, r *http.Request, user store.User, projectID *string, action string,
) bool {
	if projectID == nil {
		return true
	}
	if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user),
		projectID, authz.ResourceProjects, action); err != nil {
		s.writeWorkItemError(w, err)
		return false
	}
	return true
}

func (s *Server) writeKanbanError(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, store.ErrBoardNotFound):
		writeDetail(w, http.StatusNotFound, "看板不存在", nil)
	case errors.Is(err, store.ErrColumnNotFound):
		writeDetail(w, http.StatusNotFound, "列不存在", nil)
	case errors.Is(err, store.ErrWorkItemNotFound):
		writeDetail(w, http.StatusNotFound, "工作项不存在", nil)
	case errors.Is(err, store.ErrWorkItemNotOnBoard):
		writeDetail(w, http.StatusNotFound, "工作项不属于此看板项目", nil)
	default:
		s.writeWorkItemError(w, err)
	}
}

func (s *Server) listKanbanBoards(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	var projectID *string
	if raw := r.URL.Query().Get("project_id"); raw != "" {
		if !uuidPattern.MatchString(raw) {
			writeFieldErrors(w, uuidField(queryLoc("project_id"), raw))
			return
		}
		projectID = &raw
	}
	if !s.authorizeKanbanProject(w, r, user, projectID, authz.ActionView) {
		return
	}
	boards, err := s.store.ListBoards(r.Context(), projectID)
	if err != nil {
		s.writeKanbanError(w, err)
		return
	}
	rows := make([]kanbanBoardSummary, 0, len(boards))
	for _, board := range boards {
		rows = append(rows, toBoardSummary(board))
	}
	writeJSON(w, http.StatusOK, rows)
}

// createKanbanBoard validates project and board creation fields before passing the actor and input to storage.
func (s *Server) createKanbanBoard(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	var body struct {
		ProjectID      *string `json:"project_id"`
		Name           *string `json:"name"`
		Description    *string `json:"description"`
		BoardType      *string `json:"board_type"`
		ShowCycleTime  *bool   `json:"show_cycle_time"`
		ShowLeadTime   *bool   `json:"show_lead_time"`
		ShowThroughput *bool   `json:"show_throughput"`
		ShowCFD        *bool   `json:"show_cfd"`
		Columns        []struct {
			Name            *string  `json:"name"`
			StatusKey       *string  `json:"status_key"`
			Statuses        []string `json:"statuses"`
			WIPLimit        *int     `json:"wip_limit"`
			Color           *string  `json:"color"`
			SortOrder       *int     `json:"sort_order"`
			IsDoneColumn    *bool    `json:"is_done_column"`
			IsBlockedColumn *bool    `json:"is_blocked_column"`
		} `json:"columns"`
		Swimlanes []struct {
			Name             *string `json:"name"`
			Color            *string `json:"color"`
			SortOrder        *int    `json:"sort_order"`
			FilterPriority   *string `json:"filter_priority"`
			FilterType       *string `json:"filter_type"`
			FilterAssigneeID *string `json:"filter_assignee_id"`
		} `json:"swimlanes"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if body.Name == nil {
		writeFieldErrors(w, missingField("body", "name"))
		return
	}
	if body.ProjectID != nil && !uuidPattern.MatchString(*body.ProjectID) {
		writeFieldErrors(w, uuidField(bodyLoc("project_id"), *body.ProjectID))
		return
	}
	if !s.authorizeKanbanProject(w, r, user, body.ProjectID, authz.ActionEdit) {
		return
	}
	input := store.KanbanBoardInput{
		ProjectID: body.ProjectID, Name: *body.Name, Description: body.Description,
		BoardType: "project", ShowCycleTime: true, ShowLeadTime: true,
		ShowThroughput: true, ShowCFD: true,
	}
	if body.BoardType != nil {
		input.BoardType = *body.BoardType
	}
	if body.ShowCycleTime != nil {
		input.ShowCycleTime = *body.ShowCycleTime
	}
	if body.ShowLeadTime != nil {
		input.ShowLeadTime = *body.ShowLeadTime
	}
	if body.ShowThroughput != nil {
		input.ShowThroughput = *body.ShowThroughput
	}
	if body.ShowCFD != nil {
		input.ShowCFD = *body.ShowCFD
	}
	for _, column := range body.Columns {
		if column.Name == nil {
			writeFieldErrors(w, missingField("body", "columns", "name"))
			return
		}
		if column.StatusKey == nil {
			writeFieldErrors(w, missingField("body", "columns", "status_key"))
			return
		}
		entry := store.KanbanColumnInput{
			Name: *column.Name, StatusKey: *column.StatusKey, Statuses: column.Statuses,
			WIPLimit: column.WIPLimit, Color: column.Color, SortOrder: column.SortOrder,
		}
		if column.IsDoneColumn != nil {
			entry.IsDoneColumn = *column.IsDoneColumn
		}
		if column.IsBlockedColumn != nil {
			entry.IsBlockedColumn = *column.IsBlockedColumn
		}
		input.Columns = append(input.Columns, entry)
	}
	for _, lane := range body.Swimlanes {
		if lane.Name == nil {
			writeFieldErrors(w, missingField("body", "swimlanes", "name"))
			return
		}
		input.Swimlanes = append(input.Swimlanes, store.KanbanSwimlaneInput{
			Name: *lane.Name, Color: lane.Color, SortOrder: lane.SortOrder,
			FilterPriority: lane.FilterPriority, FilterType: lane.FilterType,
			FilterAssigneeID: lane.FilterAssigneeID,
		})
	}
	board, err := s.store.CreateBoard(r.Context(), input)
	if err != nil {
		s.writeKanbanError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, kanbanBoardRef{ID: board.ID, Name: board.Name})
}

func (s *Server) getKanbanBoard(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	boardID := r.PathValue("boardID")
	if !uuidPattern.MatchString(boardID) {
		writeFieldErrors(w, uuidField(pathLoc("board_id"), boardID))
		return
	}
	board, columns, swimlanes, err := s.store.BoardByID(r.Context(), boardID)
	if err != nil {
		s.writeKanbanError(w, err)
		return
	}
	if !s.authorizeKanbanProject(w, r, user, board.ProjectID, authz.ActionView) {
		return
	}
	items := []store.WorkItem{}
	if board.ProjectID != nil {
		items, err = s.store.BoardItems(r.Context(), *board.ProjectID)
		if err != nil {
			s.writeKanbanError(w, err)
			return
		}
	}
	detail := kanbanBoardDetail{kanbanBoardSummary: toBoardSummary(board)}
	detail.Columns = make([]kanbanColumnResponse, 0, len(columns))
	for _, column := range columns {
		detail.Columns = append(detail.Columns, toColumnResponse(column, columnWIP(column, items)))
	}
	detail.Swimlanes = make([]kanbanSwimlaneResponse, 0, len(swimlanes))
	for _, lane := range swimlanes {
		detail.Swimlanes = append(detail.Swimlanes, toSwimlaneResponse(lane))
	}
	detail.Items = make([]kanbanItemResponse, 0, len(items))
	for _, item := range items {
		detail.Items = append(detail.Items, toKanbanItemResponse(item))
	}
	writeJSON(w, http.StatusOK, detail)
}

func (s *Server) updateKanbanBoard(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	boardID := r.PathValue("boardID")
	if !uuidPattern.MatchString(boardID) {
		writeFieldErrors(w, uuidField(pathLoc("board_id"), boardID))
		return
	}
	var body struct {
		Name           *string `json:"name"`
		Description    *string `json:"description"`
		IsActive       *bool   `json:"is_active"`
		ShowCycleTime  *bool   `json:"show_cycle_time"`
		ShowLeadTime   *bool   `json:"show_lead_time"`
		ShowThroughput *bool   `json:"show_throughput"`
		ShowCFD        *bool   `json:"show_cfd"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	board, _, _, err := s.store.BoardByID(r.Context(), boardID)
	if err != nil {
		s.writeKanbanError(w, err)
		return
	}
	if !s.authorizeKanbanProject(w, r, user, board.ProjectID, authz.ActionEdit) {
		return
	}
	fields := map[string]any{}
	if body.Name != nil {
		fields["name"] = *body.Name
	}
	if body.Description != nil {
		fields["description"] = *body.Description
	}
	if body.IsActive != nil {
		fields["is_active"] = *body.IsActive
	}
	if body.ShowCycleTime != nil {
		fields["show_cycle_time"] = *body.ShowCycleTime
	}
	if body.ShowLeadTime != nil {
		fields["show_lead_time"] = *body.ShowLeadTime
	}
	if body.ShowThroughput != nil {
		fields["show_throughput"] = *body.ShowThroughput
	}
	if body.ShowCFD != nil {
		fields["show_cfd"] = *body.ShowCFD
	}
	updated, err := s.store.UpdateBoard(r.Context(), boardID, fields)
	if err != nil {
		s.writeKanbanError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, kanbanBoardRef{ID: updated.ID, Name: updated.Name})
}

func (s *Server) deleteKanbanBoard(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	boardID := r.PathValue("boardID")
	if !uuidPattern.MatchString(boardID) {
		writeFieldErrors(w, uuidField(pathLoc("board_id"), boardID))
		return
	}
	board, _, _, err := s.store.BoardByID(r.Context(), boardID)
	if err != nil {
		s.writeKanbanError(w, err)
		return
	}
	if !s.authorizeKanbanProject(w, r, user, board.ProjectID, authz.ActionDelete) {
		return
	}
	if err := s.store.DeleteBoard(r.Context(), boardID); err != nil {
		s.writeKanbanError(w, err)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusNoContent)
}

func (s *Server) addKanbanColumn(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	boardID := r.PathValue("boardID")
	if !uuidPattern.MatchString(boardID) {
		writeFieldErrors(w, uuidField(pathLoc("board_id"), boardID))
		return
	}
	var body struct {
		Name            *string  `json:"name"`
		StatusKey       *string  `json:"status_key"`
		Statuses        []string `json:"statuses"`
		WIPLimit        *int     `json:"wip_limit"`
		Color           *string  `json:"color"`
		SortOrder       *int     `json:"sort_order"`
		IsDoneColumn    *bool    `json:"is_done_column"`
		IsBlockedColumn *bool    `json:"is_blocked_column"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if body.Name == nil {
		writeFieldErrors(w, missingField("body", "name"))
		return
	}
	if body.StatusKey == nil {
		writeFieldErrors(w, missingField("body", "status_key"))
		return
	}
	board, _, _, err := s.store.BoardByID(r.Context(), boardID)
	if err != nil {
		s.writeKanbanError(w, err)
		return
	}
	if !s.authorizeKanbanProject(w, r, user, board.ProjectID, authz.ActionEdit) {
		return
	}
	for _, key := range columnStatuses(body.Statuses, *body.StatusKey) {
		if err := s.store.EnsureStatusActive(r.Context(), board.ProjectID, key); err != nil {
			s.writeKanbanError(w, err)
			return
		}
	}
	column := store.KanbanColumnInput{
		Name: *body.Name, StatusKey: *body.StatusKey, Statuses: body.Statuses,
		WIPLimit: body.WIPLimit, Color: body.Color, SortOrder: body.SortOrder,
	}
	if body.IsDoneColumn != nil {
		column.IsDoneColumn = *body.IsDoneColumn
	}
	if body.IsBlockedColumn != nil {
		column.IsBlockedColumn = *body.IsBlockedColumn
	}
	stored, err := s.store.AddColumn(r.Context(), boardID, column)
	if err != nil {
		s.writeKanbanError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, kanbanColumnRef{ID: stored.ID, Name: stored.Name})
}

// columnStatuses is the set the reference validates: the statuses list when
// present, otherwise the single status key.
func columnStatuses(statuses []string, statusKey string) []string {
	if len(statuses) > 0 {
		return statuses
	}
	return []string{statusKey}
}

// updateKanbanColumn validates board and column IDs and applies the submitted column changes.
func (s *Server) updateKanbanColumn(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	boardID := r.PathValue("boardID")
	if !uuidPattern.MatchString(boardID) {
		writeFieldErrors(w, uuidField(pathLoc("board_id"), boardID))
		return
	}
	columnID := r.PathValue("columnID")
	if !uuidPattern.MatchString(columnID) {
		writeFieldErrors(w, uuidField(pathLoc("column_id"), columnID))
		return
	}
	var body struct {
		Name            *string  `json:"name"`
		Statuses        []string `json:"statuses"`
		WIPLimit        *int     `json:"wip_limit"`
		Color           *string  `json:"color"`
		SortOrder       *int     `json:"sort_order"`
		IsDoneColumn    *bool    `json:"is_done_column"`
		IsBlockedColumn *bool    `json:"is_blocked_column"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	board, _, _, err := s.store.BoardByID(r.Context(), boardID)
	if err != nil {
		s.writeKanbanError(w, err)
		return
	}
	if !s.authorizeKanbanProject(w, r, user, board.ProjectID, authz.ActionEdit) {
		return
	}
	column, err := s.store.ColumnByID(r.Context(), boardID, columnID)
	if err != nil {
		s.writeKanbanError(w, err)
		return
	}
	checked := body.Statuses
	if len(checked) == 0 {
		checked = []string{column.StatusKey}
	}
	for _, key := range checked {
		if err := s.store.EnsureStatusActive(r.Context(), board.ProjectID, key); err != nil {
			s.writeKanbanError(w, err)
			return
		}
	}
	fields := map[string]any{}
	if body.Name != nil {
		fields["name"] = *body.Name
	}
	if body.Statuses != nil {
		fields["statuses"] = encodeKanbanStatuses(body.Statuses)
	}
	if body.WIPLimit != nil {
		fields["wip_limit"] = *body.WIPLimit
	}
	if body.Color != nil {
		fields["color"] = *body.Color
	}
	if body.SortOrder != nil {
		fields["sort_order"] = *body.SortOrder
	}
	if body.IsDoneColumn != nil {
		fields["is_done_column"] = *body.IsDoneColumn
	}
	if body.IsBlockedColumn != nil {
		fields["is_blocked_column"] = *body.IsBlockedColumn
	}
	if err := s.store.UpdateColumn(r.Context(), column.ID, fields); err != nil {
		s.writeKanbanError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, kanbanColumnID{ID: column.ID})
}

func encodeKanbanStatuses(statuses []string) any {
	if len(statuses) == 0 {
		return nil
	}
	return store.EncodingStatusList(statuses)
}

func (s *Server) deleteKanbanColumn(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	boardID := r.PathValue("boardID")
	if !uuidPattern.MatchString(boardID) {
		writeFieldErrors(w, uuidField(pathLoc("board_id"), boardID))
		return
	}
	columnID := r.PathValue("columnID")
	if !uuidPattern.MatchString(columnID) {
		writeFieldErrors(w, uuidField(pathLoc("column_id"), columnID))
		return
	}
	board, _, _, err := s.store.BoardByID(r.Context(), boardID)
	if err != nil {
		s.writeKanbanError(w, err)
		return
	}
	if !s.authorizeKanbanProject(w, r, user, board.ProjectID, authz.ActionEdit) {
		return
	}
	if err := s.store.DeleteColumn(r.Context(), boardID, columnID); err != nil {
		s.writeKanbanError(w, err)
		return
	}
	// The reference answers 204 with a JSON content type, so match it.
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusNoContent)
}

func (s *Server) moveKanbanCard(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	boardID := r.PathValue("boardID")
	if !uuidPattern.MatchString(boardID) {
		writeFieldErrors(w, uuidField(pathLoc("board_id"), boardID))
		return
	}
	var body struct {
		WorkItemID *string `json:"work_item_id"`
		ToColumn   *string `json:"to_column"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if body.WorkItemID == nil {
		writeFieldErrors(w, missingField("body", "work_item_id"))
		return
	}
	if !uuidPattern.MatchString(*body.WorkItemID) {
		writeFieldErrors(w, uuidField(bodyLoc("work_item_id"), *body.WorkItemID))
		return
	}
	if body.ToColumn == nil {
		writeFieldErrors(w, missingField("body", "to_column"))
		return
	}
	board, _, _, err := s.store.BoardByID(r.Context(), boardID)
	if err != nil {
		s.writeKanbanError(w, err)
		return
	}
	if !s.authorizeKanbanProject(w, r, user, board.ProjectID, authz.ActionEdit) {
		return
	}
	actorType := "human"
	if user.UserKind == "agent" {
		actorType = "agent"
	}
	from, to, err := s.store.MoveCard(r.Context(), principal(user), actorType, boardID, *body.WorkItemID, *body.ToColumn)
	if err != nil {
		s.writeKanbanError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, kanbanMoveResponse{WorkItemID: *body.WorkItemID, From: from, To: to})
}

func (s *Server) kanbanBoardMetrics(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	boardID := r.PathValue("boardID")
	if !uuidPattern.MatchString(boardID) {
		writeFieldErrors(w, uuidField(pathLoc("board_id"), boardID))
		return
	}
	days := 30
	if raw := r.URL.Query().Get("days"); raw != "" {
		parsed, err := strconv.Atoi(raw)
		if err != nil {
			writeFieldErrors(w, intField(queryLoc("days"), raw))
			return
		}
		if parsed < 1 {
			writeFieldErrors(w, greaterEqual(queryLoc("days"), parsed, 1))
			return
		}
		if parsed > 365 {
			writeFieldErrors(w, lessEqual(queryLoc("days"), parsed, 365))
			return
		}
		days = parsed
	}
	_ = days
	board, _, _, err := s.store.BoardByID(r.Context(), boardID)
	if err != nil {
		s.writeKanbanError(w, err)
		return
	}
	if !s.authorizeKanbanProject(w, r, user, board.ProjectID, authz.ActionView) {
		return
	}
	metrics, err := s.store.BoardMetrics(r.Context(), boardID)
	if err != nil {
		s.writeKanbanError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, kanbanMetricsResponse{
		BoardID: boardID, AvgCycleTimeDays: metrics.AvgCycleTimeDays,
		AvgLeadTimeDays: metrics.AvgLeadTimeDays, ThroughputItems: metrics.ThroughputItems,
		CycleTimeDistribution: metrics.CycleTimeDistribution,
		LeadTimeDistribution:  metrics.LeadTimeDistribution,
		CFDData:               metrics.CFDData, TotalMoves: metrics.TotalMoves,
	})
}
