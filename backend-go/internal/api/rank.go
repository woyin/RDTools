package api

import (
	"encoding/json"
	"errors"
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// rankWorkItem ports work_items.router.rank_work_item: place one item next to
// a neighbour through the fractional rank helpers.
func (s *Server) rankWorkItem(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	workItemID := r.PathValue("id")
	if !uuidPattern.MatchString(workItemID) {
		writeFieldErrors(w, uuidField(pathLoc("work_item_id"), workItemID))
		return
	}
	var body struct {
		BeforeID         *string `json:"before_id"`
		AfterID          *string `json:"after_id"`
		ExpectedRevision *int    `json:"expected_revision"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if body.BeforeID != nil && !uuidPattern.MatchString(*body.BeforeID) {
		writeFieldErrors(w, uuidField(bodyLoc("before_id"), *body.BeforeID))
		return
	}
	if body.AfterID != nil && !uuidPattern.MatchString(*body.AfterID) {
		writeFieldErrors(w, uuidField(bodyLoc("after_id"), *body.AfterID))
		return
	}
	item, err := s.store.RankWorkItem(r.Context(), principal(user), workItemID,
		body.BeforeID, body.AfterID, body.ExpectedRevision)
	if err != nil {
		var anchor store.RankAnchorNotFound
		if errors.As(err, &anchor) {
			writeDetail(w, http.StatusNotFound, "排序参照事项不存在", nil)
			return
		}
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, toWorkItemResponse(item))
}
