package api

import (
	"net/http"
	"strconv"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func (s *Server) listWorkItemIntakeDrafts(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	query := r.URL.Query()
	var project *string
	if query.Has("project_id") {
		id := query.Get("project_id")
		if !uuidPattern.MatchString(id) {
			writeFieldErrors(w, uuidField([]any{"query", "project_id"}, id))
			return
		}
		project = &id
	}
	limit := 50
	if query.Has("limit") {
		value, err := strconv.Atoi(query.Get("limit"))
		if err != nil || value < 1 || value > 200 {
			writeDetail(w, 422, "limit 必须为 1 到 200 的整数", nil)
			return
		}
		limit = value
	}
	pending := true
	if query.Has("pending_only") {
		switch strings.ToLower(query.Get("pending_only")) {
		case "true", "1", "yes", "on", "y", "t":
		case "false", "0", "no", "off", "n", "f":
			pending = false
		default:
			writeDetail(w, 422, "pending_only 必须为布尔值", nil)
			return
		}
	}
	drafts, err := s.store.WorkItemIntakeDrafts(r.Context(), store.Principal(user.ID, user.Role == "admin"), project, pending, limit)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	result := make([]refinementDraftResponse, 0, len(drafts))
	for _, draft := range drafts {
		result = append(result, toRefinementDraftResponse(draft))
	}
	writeJSON(w, 200, result)
}

func (s *Server) getWorkItemIntakeDraft(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	id := r.PathValue("draft_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("draft_id"), id))
		return
	}
	draft, err := s.store.WorkItemIntakeDraft(r.Context(), store.Principal(user.ID, user.Role == "admin"), id)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, 200, toRefinementDraftResponse(draft))
}
