package api

import (
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// flowDiagnosis handles GET /api/v1/ai-governance/projects/{project_id}/flow-diagnosis.
// It is read-only, reuses the project governance view guard, and delegates the
// bounded, visibility-aware diagnosis queries to the store.
func (s *Server) flowDiagnosis(w http.ResponseWriter, r *http.Request) {
	user, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionView)
	if !ok {
		return
	}
	result, err := s.store.FlowDiagnosis(r.Context(), store.Principal(user.ID, user.Role == "admin"), projectID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, result)
}
