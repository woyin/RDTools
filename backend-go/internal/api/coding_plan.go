package api

import (
	"net/http"
	"strconv"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// codingPlan returns the read-only E10 coding task plan for one work item.
// It uses the shared aiGovernanceWorkItem guard so work-item view permission is
// enforced before any store query, and it never creates or approves a run.
func (s *Server) codingPlan(w http.ResponseWriter, r *http.Request) {
	item, user, ok := s.aiGovernanceWorkItem(w, r, authz.ActionView)
	if !ok {
		return
	}
	limit := 8
	maxChars := 1500
	if raw := strings.TrimSpace(r.URL.Query().Get("limit")); raw != "" {
		if parsed, err := strconv.Atoi(raw); err == nil {
			limit = parsed
		}
	}
	if raw := strings.TrimSpace(r.URL.Query().Get("max_items")); raw != "" {
		if parsed, err := strconv.Atoi(raw); err == nil {
			limit = parsed
		}
	}
	if raw := strings.TrimSpace(r.URL.Query().Get("max_chars")); raw != "" {
		if parsed, err := strconv.Atoi(raw); err == nil {
			maxChars = parsed
		}
	}
	payload, err := s.store.CodingPlan(r.Context(), item, user.ID, user.Role == "admin", limit, maxChars)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, payload)
}
