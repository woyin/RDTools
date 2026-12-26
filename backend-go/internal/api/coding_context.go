package api

import (
	"net/http"
	"strconv"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// codingContext returns a bounded, read-only context bundle for an AI coding
// agent. Access is checked with the same work-item rule as the other
// ai-governance endpoints, and every section is scoped to that item's project.
func (s *Server) codingContext(w http.ResponseWriter, r *http.Request) {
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
	if limit <= 0 {
		limit = 8
	}
	if limit > 20 {
		limit = 20
	}
	if maxChars <= 0 {
		maxChars = 1500
	}
	if maxChars < 100 {
		maxChars = 100
	}
	if maxChars > 8000 {
		maxChars = 8000
	}
	payload, err := s.store.CodingContext(r.Context(), item, user.ID, user.Role == "admin", limit, maxChars)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, payload)
}
