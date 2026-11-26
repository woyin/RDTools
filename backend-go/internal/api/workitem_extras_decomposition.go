package api

import (
	"encoding/json"
	"net/http"
	"unicode/utf8"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// reviewWorkItemDecompositionDraft validates the draft revision and edited decomposition items before passing the authenticated actor to the store.
func (s *Server) reviewWorkItemDecompositionDraft(w http.ResponseWriter, r *http.Request) {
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
		Revision int `json:"expected_revision"`
		Items    []struct {
			store.WorkItemDecompositionReviewItem
			Provenance json.RawMessage `json:"provenance"`
		} `json:"items"`
	}
	invalid := func() { writeDetail(w, 422, "子项清单审阅数据无效", nil) }
	if decodeStrict(readBody(r), &body) != nil || body.Revision < 1 || len(body.Items) < 1 || len(body.Items) > 50 {
		invalid()
		return
	}
	items := make([]store.WorkItemDecompositionReviewItem, 0, len(body.Items))
	for _, reviewed := range body.Items {
		item := reviewed.WorkItemDecompositionReviewItem
		if item.ID == "" || utf8.RuneCountInString(item.ID) > 100 || item.Title == "" || utf8.RuneCountInString(item.Title) > 500 || !workItemTypes[item.Type] || item.StoryPoints != nil && *item.StoryPoints < 0 || item.EstimateBasis != nil && utf8.RuneCountInString(*item.EstimateBasis) > 1000 || item.Reason != nil && utf8.RuneCountInString(*item.Reason) > 2000 || len(item.Criteria) > 100 || len(item.DependsOn) > 100 {
			invalid()
			return
		}
		if item.Criteria == nil {
			item.Criteria = []string{}
		}
		if item.DependsOn == nil {
			item.DependsOn = []string{}
		}
		items = append(items, item)
	}
	draft, err := s.store.ReviewWorkItemDecompositionDraft(r.Context(), store.Principal(user.ID, user.Role == "admin"), id, body.Revision, items)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, 200, toRefinementDraftResponse(draft))
}
