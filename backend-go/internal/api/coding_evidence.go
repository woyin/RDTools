package api

import (
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// codingEvidence returns the read-only E05 aggregation of real coding evidence
// for one work item. Authorization and per-item visibility are enforced by the
// shared aiGovernanceWorkItem guard before any store query runs.
func (s *Server) codingEvidence(w http.ResponseWriter, r *http.Request) {
	item, _, ok := s.aiGovernanceWorkItem(w, r, authz.ActionView)
	if !ok {
		return
	}
	projectID := ""
	if item.ProjectID != nil {
		projectID = *item.ProjectID
	}
	payload, err := s.store.CodingEvidence(r.Context(), item.ID, projectID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, payload)
}
