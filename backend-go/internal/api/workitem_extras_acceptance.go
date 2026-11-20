package api

import (
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func (s *Server) reviewWorkItemAcceptanceDraft(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	id := r.PathValue("draft_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("draft_id"), id))
		return
	}
	var outer struct {
		Revision int                                 `json:"expected_revision"`
		Items    []store.WorkItemAcceptanceDraftItem `json:"items"`
	}
	if decodeStrict(readBody(r), &outer) != nil || outer.Revision < 1 || len(outer.Items) < 1 || len(outer.Items) > 100 {
		writeDetail(w, 422, "验收清单审阅数据无效", nil)
		return
	}
	for _, item := range outer.Items {
		if item.Text == "" {
			writeDetail(w, 422, "验收项 text 必须非空", nil)
			return
		}
	}
	draft, err := s.store.ReviewWorkItemAcceptanceDraft(r.Context(), store.Principal(user.ID, user.Role == "admin"), id, outer.Revision, outer.Items)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, 200, toRefinementDraftResponse(draft))
}
