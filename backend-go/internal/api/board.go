package api

import (
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// GET /work-items/board ports get_project_board: the active sprint's items when
// one runs, otherwise the project backlog.

type boardSprintRef struct {
	ID   string `json:"id"`
	Name string `json:"name"`
}

type boardColumnResponse struct {
	Key      string   `json:"key"`
	Label    string   `json:"label"`
	Statuses []string `json:"statuses"`
	WIPLimit *int     `json:"wip_limit"`
}

type projectBoardResponse struct {
	ProjectID  string                 `json:"project_id"`
	ProjectKey string                 `json:"project_key"`
	Mode       string                 `json:"mode"`
	Sprint     *boardSprintRef        `json:"sprint"`
	Columns    []boardColumnResponse  `json:"columns"`
	Unmapped   []store.BoardStatusRef `json:"unmapped_statuses"`
	Items      []workItemResponse     `json:"items"`
	EpicTitles map[string]string      `json:"epic_titles"`
	Users      map[string]string      `json:"users"`
}

func (s *Server) projectBoard(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	projectKey := r.URL.Query().Get("project")
	if projectKey == "" {
		writeFieldErrors(w, missingField("query", "project"))
		return
	}
	view := r.URL.Query().Get("view")
	if view == "" {
		view = "auto"
	}
	if view != "auto" && view != "backlog" {
		writeFieldErrors(w, patternField(queryLoc("view"), view, "^(auto|backlog)$"))
		return
	}
	board, err := s.store.ProjectBoard(r.Context(), principal(user), projectKey, view)
	if err != nil {
		s.writeSprintError(w, err)
		return
	}
	items := make([]workItemResponse, 0, len(board.Items))
	for _, item := range board.Items {
		items = append(items, toWorkItemResponse(item))
	}
	briefs, err := s.store.SprintBriefs(r.Context(), itemIDs(board.Items))
	if err != nil {
		s.writeSprintError(w, err)
		return
	}
	for index := range items {
		if brief, ok := briefs[items[index].ID]; ok {
			items[index].Sprint = brief
		}
	}
	columns := make([]boardColumnResponse, 0, len(board.Columns))
	for _, column := range board.Columns {
		columns = append(columns, boardColumnResponse{
			Key: column.Key, Label: column.Label, Statuses: column.Statuses, WIPLimit: column.WIPLimit,
		})
	}
	response := projectBoardResponse{
		ProjectID: board.ProjectID, ProjectKey: board.ProjectKey, Mode: board.Mode,
		Columns: columns, Unmapped: board.Unmapped, Items: items,
		EpicTitles: board.EpicTitles, Users: board.Users,
	}
	if board.SprintID != nil && board.SprintName != nil {
		response.Sprint = &boardSprintRef{ID: *board.SprintID, Name: *board.SprintName}
	}
	writeJSON(w, http.StatusOK, response)
}

func itemIDs(items []store.WorkItem) []string {
	ids := make([]string, 0, len(items))
	for _, item := range items {
		ids = append(ids, item.ID)
	}
	return ids
}
