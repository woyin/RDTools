package api

import (
	"encoding/json"
	"net/http"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// reviewWorkItemTriageDraft validates edited triage fields and revision before submitting the review as the authenticated actor.
func (s *Server) reviewWorkItemTriageDraft(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	id := r.PathValue("draft_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("draft_id"), id))
		return
	}
	var body struct {
		Revision  int             `json:"expected_revision"`
		Type      *string         `json:"type"`
		Priority  *string         `json:"priority"`
		Owner     json.RawMessage `json:"owner_id"`
		Component json.RawMessage `json:"component_id"`
		Parent    json.RawMessage `json:"parent_id"`
		Labels    json.RawMessage `json:"label_ids"`
	}
	invalid := func() { writeDetail(w, 422, "分诊审阅参数无效", nil) }
	if decodeStrict(readBody(r), &body) != nil || body.Revision < 1 || (body.Type != nil && !workItemTypes[*body.Type]) || (body.Priority != nil && !workItemPriorities[*body.Priority]) {
		invalid()
		return
	}
	choices := map[string]any{}
	if body.Type != nil {
		choices["type"] = *body.Type
	}
	if body.Priority != nil {
		choices["priority"] = *body.Priority
	}
	for name, raw := range map[string]json.RawMessage{"owner_id": body.Owner, "component_id": body.Component, "parent_id": body.Parent} {
		if raw == nil {
			continue
		}
		value, err := optionalUUID(raw)
		if err != nil {
			invalid()
			return
		}
		if value == nil {
			choices[name] = nil
		} else {
			choices[name] = strings.ToLower(*value)
		}
	}
	if body.Labels != nil {
		var labels []string
		if json.Unmarshal(body.Labels, &labels) != nil {
			invalid()
			return
		}
		if labels == nil {
			labels = []string{}
		}
		for i, id := range labels {
			if !uuidPattern.MatchString(id) {
				invalid()
				return
			}
			labels[i] = strings.ToLower(id)
		}
		choices["label_ids"] = labels
	}
	draft, err := s.store.ReviewWorkItemTriageDraft(r.Context(), store.Principal(user.ID, user.Role == "admin"), id, body.Revision, choices)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, 200, toRefinementDraftResponse(draft))
}
