package api

import (
	"context"
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// attachSprints fills response.sprint (planning/active membership) the way
// attach_sprint_info does; a work item sits in at most one such sprint.
func (s *Server) attachSprints(ctx context.Context, responses []workItemResponse) error {
	if len(responses) == 0 {
		return nil
	}
	ids := make([]string, 0, len(responses))
	for _, response := range responses {
		ids = append(ids, response.ID)
	}
	briefs, err := s.store.SprintBriefs(ctx, ids)
	if err != nil {
		return err
	}
	for index := range responses {
		if brief, ok := briefs[responses[index].ID]; ok {
			responses[index].Sprint = brief
		}
	}
	return nil
}

// writeWorkItemWithSprint serialises one item with its sprint brief.
func (s *Server) writeWorkItemWithSprint(w http.ResponseWriter, r *http.Request, status int, item store.WorkItem) {
	response := toWorkItemResponse(item)
	briefs, err := s.store.SprintBriefs(r.Context(), []string{item.ID})
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if brief, ok := briefs[item.ID]; ok {
		response.Sprint = brief
	}
	writeJSON(w, status, response)
}
