package api

import (
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// codingImpact serves GET /api/v1/ai-governance/projects/{project_id}/coding-impact.
// It is read-only and reuses the AI governance project view guard.
func (s *Server) codingImpact(w http.ResponseWriter, r *http.Request) {
	_, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionView)
	if !ok {
		return
	}
	days, problem := readQueryInt(r, "days", 30, 1, 365)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	report, err := s.store.GetCodingImpact(r.Context(), projectID, days)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, report)
}
