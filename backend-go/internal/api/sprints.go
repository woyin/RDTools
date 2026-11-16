package api

import (
	"encoding/json"
	"errors"
	"net/http"
	"strconv"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// Sprint endpoints. The reference is app/sprints/router.py.

type sprintResponse struct {
	ID        string  `json:"id"`
	ProjectID string  `json:"project_id"`
	Name      string  `json:"name"`
	Goal      *string `json:"goal"`
	Status    string  `json:"status"`
	StartDate *string `json:"start_date"`
	EndDate   *string `json:"end_date"`
	CreatedAt string  `json:"created_at"`
	UpdatedAt string  `json:"updated_at"`
}

type sprintItemResponse struct {
	ID               string   `json:"id"`
	WorkItemRank     *string  `json:"work_item_rank"`
	SprintID         string   `json:"sprint_id"`
	WorkItemID       string   `json:"work_item_id"`
	AssigneeID       *string  `json:"assignee_id"`
	ReviewerID       *string  `json:"reviewer_id"`
	ItemType         *string  `json:"item_type"`
	Title            string   `json:"title"`
	Description      *string  `json:"description"`
	Status           string   `json:"status"`
	StoryPoints      *float64 `json:"story_points"`
	WorkItemNumber   *int     `json:"work_item_number"`
	WorkItemKey      *string  `json:"work_item_key"`
	WorkItemStatus   *string  `json:"work_item_status"`
	WorkItemOwnerID  *string  `json:"work_item_owner_id"`
	WorkItemRevision *int     `json:"work_item_revision"`
	CreatedAt        string   `json:"created_at"`
	UpdatedAt        string   `json:"updated_at"`
}

type sprintCompleteResponse struct {
	CompletedItems  int    `json:"completed_items"`
	UnfinishedItems int    `json:"unfinished_items"`
	MovedItems      int    `json:"moved_items"`
	SnapshotDate    string `json:"snapshot_date"`
}

type sprintBoardResponse struct {
	SprintID string                          `json:"sprint_id"`
	Board    map[string][]sprintItemResponse `json:"board"`
}

var sprintStatuses = []string{store.SprintPlanning, store.SprintActive, store.SprintCompleted, store.SprintCancelled}

func dateText(value *time.Time) *string {
	if value == nil {
		return nil
	}
	formatted := value.Format("2006-01-02")
	return &formatted
}

func toSprintResponse(sprint store.Sprint) sprintResponse {
	return sprintResponse{
		ID: sprint.ID, ProjectID: sprint.ProjectID, Name: sprint.Name, Goal: sprint.Goal,
		Status: sprint.Status, StartDate: dateText(sprint.StartDate), EndDate: dateText(sprint.EndDate),
		CreatedAt: pythonDateTime(sprint.CreatedAt), UpdatedAt: pythonDateTime(sprint.UpdatedAt),
	}
}

func toSprintItemResponse(item store.SprintItem) sprintItemResponse {
	var key *string
	if item.Key != nil && item.Number != nil {
		computed := *item.Key + "-" + strconv.Itoa(*item.Number)
		key = &computed
	}
	itemType := item.ItemType
	status := item.Status
	revision := item.Revision
	return sprintItemResponse{
		ID: item.ID, WorkItemRank: item.Rank, SprintID: item.SprintID, WorkItemID: item.WorkItemID,
		AssigneeID: item.AssigneeID, ReviewerID: item.ReviewerID, ItemType: &itemType,
		Title: item.Title, Description: item.Description, Status: status, StoryPoints: item.StoryPoints,
		WorkItemNumber: item.Number, WorkItemKey: key, WorkItemStatus: &status,
		WorkItemOwnerID: item.OwnerID, WorkItemRevision: &revision,
		CreatedAt: pythonDateTime(item.CreatedAt), UpdatedAt: pythonDateTime(item.UpdatedAt),
	}
}

func (s *Server) writeSprintError(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, store.ErrSprintNotFound):
		writeDetail(w, http.StatusNotFound, "迭代不存在", nil)
	case errors.Is(err, store.ErrSprintItemNotFound):
		writeDetail(w, http.StatusNotFound, "迭代事项不存在", nil)
	default:
		s.writeWorkItemError(w, err)
	}
}

// parseOptionalDate validates a YYYY-MM-DD field.
func parseOptionalDate(w http.ResponseWriter, loc []any, raw *string) (*string, bool) {
	if raw == nil || *raw == "" {
		return nil, true
	}
	parsed, err := time.Parse("2006-01-02", *raw)
	if err != nil {
		writeFieldErrors(w, dateField(loc, *raw))
		return nil, false
	}
	formatted := parsed.Format("2006-01-02")
	return &formatted, true
}

func (s *Server) listSprints(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	raw := r.URL.Query().Get("project_id")
	if raw == "" {
		writeDetail(w, http.StatusBadRequest, "project_id 必填", nil)
		return
	}
	if !uuidPattern.MatchString(raw) {
		writeFieldErrors(w, uuidField(queryLoc("project_id"), raw))
		return
	}
	skip, limit := 0, 50
	if value := r.URL.Query().Get("skip"); value != "" {
		parsed, err := strconv.Atoi(value)
		if err != nil {
			writeFieldErrors(w, intField(queryLoc("skip"), value))
			return
		}
		if parsed < 0 {
			writeFieldErrors(w, greaterEqual(queryLoc("skip"), parsed, 0))
			return
		}
		skip = parsed
	}
	if value := r.URL.Query().Get("limit"); value != "" {
		parsed, err := strconv.Atoi(value)
		if err != nil {
			writeFieldErrors(w, intField(queryLoc("limit"), value))
			return
		}
		if parsed < 1 {
			writeFieldErrors(w, greaterEqual(queryLoc("limit"), parsed, 1))
			return
		}
		if parsed > 200 {
			writeFieldErrors(w, lessEqual(queryLoc("limit"), parsed, 200))
			return
		}
		limit = parsed
	}
	sprints, err := s.store.ListSprints(r.Context(), principal(user), raw, skip, limit)
	if err != nil {
		s.writeSprintError(w, err)
		return
	}
	out := make([]sprintResponse, 0, len(sprints))
	for _, sprint := range sprints {
		out = append(out, toSprintResponse(sprint))
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *Server) getSprint(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	sprintID := r.PathValue("sprintID")
	if !uuidPattern.MatchString(sprintID) {
		writeFieldErrors(w, uuidField(pathLoc("sprint_id"), sprintID))
		return
	}
	sprint, err := s.store.GetSprint(r.Context(), principal(user), sprintID)
	if err != nil {
		s.writeSprintError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, toSprintResponse(sprint))
}

func (s *Server) createSprint(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	var body struct {
		ProjectID *string `json:"project_id"`
		Name      *string `json:"name"`
		Goal      *string `json:"goal"`
		StartDate *string `json:"start_date"`
		EndDate   *string `json:"end_date"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if body.ProjectID == nil {
		writeFieldErrors(w, missingField("body", "project_id"))
		return
	}
	if !uuidPattern.MatchString(*body.ProjectID) {
		writeFieldErrors(w, uuidField(bodyLoc("project_id"), *body.ProjectID))
		return
	}
	if body.Name == nil {
		writeFieldErrors(w, missingField("body", "name"))
		return
	}
	start, ok := parseOptionalDate(w, bodyLoc("start_date"), body.StartDate)
	if !ok {
		return
	}
	end, ok := parseOptionalDate(w, bodyLoc("end_date"), body.EndDate)
	if !ok {
		return
	}
	sprint, err := s.store.CreateSprint(r.Context(), principal(user), store.SprintCreate{
		ProjectID: *body.ProjectID, Name: *body.Name, Goal: body.Goal, StartDate: start, EndDate: end,
	})
	if err != nil {
		s.writeSprintError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, toSprintResponse(sprint))
}

func (s *Server) updateSprint(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	sprintID := r.PathValue("sprintID")
	if !uuidPattern.MatchString(sprintID) {
		writeFieldErrors(w, uuidField(pathLoc("sprint_id"), sprintID))
		return
	}
	var body struct {
		Name      *string `json:"name"`
		Goal      *string `json:"goal"`
		Status    *string `json:"status"`
		StartDate *string `json:"start_date"`
		EndDate   *string `json:"end_date"`
	}
	raw := readBody(r)
	if err := json.Unmarshal(raw, &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	input := store.SprintUpdate{}
	if body.Name != nil {
		input.Name = body.Name
	}
	if hasJSONKey(raw, "goal") {
		input.HasGoal = true
		input.Goal = body.Goal
	}
	if body.Status != nil {
		if !containsString(sprintStatuses, *body.Status) {
			writeFieldErrors(w, enumField(bodyLoc("status"), *body.Status, sprintStatuses))
			return
		}
		input.Status = body.Status
	}
	if hasJSONKey(raw, "start_date") {
		start, ok := parseOptionalDate(w, bodyLoc("start_date"), body.StartDate)
		if !ok {
			return
		}
		input.HasStart = true
		input.StartDate = start
	}
	if hasJSONKey(raw, "end_date") {
		end, ok := parseOptionalDate(w, bodyLoc("end_date"), body.EndDate)
		if !ok {
			return
		}
		input.HasEnd = true
		input.EndDate = end
	}
	sprint, err := s.store.UpdateSprint(r.Context(), principal(user), sprintID, input)
	if err != nil {
		s.writeSprintError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, toSprintResponse(sprint))
}

func (s *Server) deleteSprint(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	sprintID := r.PathValue("sprintID")
	if !uuidPattern.MatchString(sprintID) {
		writeFieldErrors(w, uuidField(pathLoc("sprint_id"), sprintID))
		return
	}
	if err := s.store.DeleteSprint(r.Context(), principal(user), sprintID); err != nil {
		s.writeSprintError(w, err)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusNoContent)
}

func (s *Server) startSprint(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	sprintID := r.PathValue("sprintID")
	if !uuidPattern.MatchString(sprintID) {
		writeFieldErrors(w, uuidField(pathLoc("sprint_id"), sprintID))
		return
	}
	sprint, err := s.store.StartSprint(r.Context(), principal(user), sprintID)
	if err != nil {
		s.writeSprintError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, toSprintResponse(sprint))
}

func (s *Server) completeSprint(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	sprintID := r.PathValue("sprintID")
	if !uuidPattern.MatchString(sprintID) {
		writeFieldErrors(w, uuidField(pathLoc("sprint_id"), sprintID))
		return
	}
	var body struct {
		MoveUnfinished *string `json:"move_unfinished"`
		NextSprintID   *string `json:"next_sprint_id"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if body.MoveUnfinished == nil {
		writeFieldErrors(w, missingField("body", "move_unfinished"))
		return
	}
	if *body.MoveUnfinished != "backlog" && *body.MoveUnfinished != "next_sprint" {
		writeFieldErrors(w, literalField(bodyLoc("move_unfinished"), *body.MoveUnfinished,
			[]string{"backlog", "next_sprint"}))
		return
	}
	if body.NextSprintID != nil && !uuidPattern.MatchString(*body.NextSprintID) {
		writeFieldErrors(w, uuidField(bodyLoc("next_sprint_id"), *body.NextSprintID))
		return
	}
	outcome, err := s.store.CompleteSprint(r.Context(), principal(user), sprintID, *body.MoveUnfinished, body.NextSprintID)
	if err != nil {
		s.writeSprintError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, sprintCompleteResponse{
		CompletedItems: outcome.CompletedItems, UnfinishedItems: outcome.UnfinishedItems,
		MovedItems: outcome.MovedItems, SnapshotDate: outcome.SnapshotDate.Format("2006-01-02"),
	})
}

func (s *Server) listSprintItems(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	sprintID := r.PathValue("sprintID")
	if !uuidPattern.MatchString(sprintID) {
		writeFieldErrors(w, uuidField(pathLoc("sprint_id"), sprintID))
		return
	}
	items, err := s.store.ListSprintItems(r.Context(), principal(user), sprintID)
	if err != nil {
		s.writeSprintError(w, err)
		return
	}
	out := make([]sprintItemResponse, 0, len(items))
	for _, item := range items {
		out = append(out, toSprintItemResponse(item))
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *Server) addSprintItem(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	sprintID := r.PathValue("sprintID")
	if !uuidPattern.MatchString(sprintID) {
		writeFieldErrors(w, uuidField(pathLoc("sprint_id"), sprintID))
		return
	}
	var body struct {
		WorkItemID *string `json:"work_item_id"`
		AssigneeID *string `json:"assignee_id"`
		ReviewerID *string `json:"reviewer_id"`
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
	if body.AssigneeID != nil && !uuidPattern.MatchString(*body.AssigneeID) {
		writeFieldErrors(w, uuidField(bodyLoc("assignee_id"), *body.AssigneeID))
		return
	}
	if body.ReviewerID != nil && !uuidPattern.MatchString(*body.ReviewerID) {
		writeFieldErrors(w, uuidField(bodyLoc("reviewer_id"), *body.ReviewerID))
		return
	}
	item, err := s.store.AddSprintItem(r.Context(), principal(user), sprintID, store.SprintItemCreate{
		WorkItemID: *body.WorkItemID, AssigneeID: body.AssigneeID, ReviewerID: body.ReviewerID,
	})
	if err != nil {
		s.writeSprintError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, toSprintItemResponse(item))
}

func (s *Server) updateSprintItem(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	sprintID := r.PathValue("sprintID")
	itemID := r.PathValue("itemID")
	if !uuidPattern.MatchString(sprintID) {
		writeFieldErrors(w, uuidField(pathLoc("sprint_id"), sprintID))
		return
	}
	if !uuidPattern.MatchString(itemID) {
		writeFieldErrors(w, uuidField(pathLoc("item_id"), itemID))
		return
	}
	var body struct {
		AssigneeID *string `json:"assignee_id"`
		ReviewerID *string `json:"reviewer_id"`
	}
	raw := readBody(r)
	if err := json.Unmarshal(raw, &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if body.AssigneeID != nil && !uuidPattern.MatchString(*body.AssigneeID) {
		writeFieldErrors(w, uuidField(bodyLoc("assignee_id"), *body.AssigneeID))
		return
	}
	if body.ReviewerID != nil && !uuidPattern.MatchString(*body.ReviewerID) {
		writeFieldErrors(w, uuidField(bodyLoc("reviewer_id"), *body.ReviewerID))
		return
	}
	input := store.SprintItemUpdate{}
	if hasJSONKey(raw, "assignee_id") {
		input.HasAssignee = true
		input.AssigneeID = body.AssigneeID
	}
	if hasJSONKey(raw, "reviewer_id") {
		input.HasReviewer = true
		input.ReviewerID = body.ReviewerID
	}
	item, err := s.store.UpdateSprintItem(r.Context(), principal(user), sprintID, itemID, input)
	if err != nil {
		s.writeSprintError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, toSprintItemResponse(item))
}

func (s *Server) removeSprintItem(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	sprintID := r.PathValue("sprintID")
	itemID := r.PathValue("itemID")
	if !uuidPattern.MatchString(sprintID) {
		writeFieldErrors(w, uuidField(pathLoc("sprint_id"), sprintID))
		return
	}
	if !uuidPattern.MatchString(itemID) {
		writeFieldErrors(w, uuidField(pathLoc("item_id"), itemID))
		return
	}
	if err := s.store.RemoveSprintItem(r.Context(), principal(user), sprintID, itemID); err != nil {
		s.writeSprintError(w, err)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusNoContent)
}

func (s *Server) sprintBoard(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	sprintID := r.PathValue("sprintID")
	if !uuidPattern.MatchString(sprintID) {
		writeFieldErrors(w, uuidField(pathLoc("sprint_id"), sprintID))
		return
	}
	buckets, err := s.store.SprintBoardBuckets(r.Context(), principal(user), sprintID)
	if err != nil {
		s.writeSprintError(w, err)
		return
	}
	board := map[string][]sprintItemResponse{}
	for bucket, items := range buckets {
		out := make([]sprintItemResponse, 0, len(items))
		for _, item := range items {
			out = append(out, toSprintItemResponse(item))
		}
		board[bucket] = out
	}
	writeJSON(w, http.StatusOK, sprintBoardResponse{SprintID: sprintID, Board: board})
}

// hasJSONKey reports whether the request body set a field, which is how the
// reference tells an omitted field from an explicit null.
func hasJSONKey(raw []byte, name string) bool {
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(raw, &fields); err != nil {
		return false
	}
	_, present := fields[name]
	return present
}

func containsString(values []string, wanted string) bool {
	for _, value := range values {
		if value == wanted {
			return true
		}
	}
	return false
}
