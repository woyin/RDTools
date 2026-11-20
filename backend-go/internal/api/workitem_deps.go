package api

import (
	"encoding/json"
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func (s *Server) workItemLinks(w http.ResponseWriter, r *http.Request) {
	action := "edit"
	if r.Method == http.MethodGet {
		action = "view"
	}
	item, user, ok := s.loadWorkItem(w, r, r.PathValue("id"), action)
	if !ok {
		return
	}
	ctx := r.Context()
	principal := store.Principal(user.ID, user.Role == "admin")
	var err error
	switch r.Method {
	case http.MethodGet:
		var links []store.WikiObject
		links, err = s.store.ListExtraWorkItemLinks(ctx, principal, item.ID)
		if err == nil {
			writeJSON(w, 200, links)
		}
	case http.MethodPost:
		var input struct {
			TargetID string `json:"target_id"`
			LinkType string `json:"link_type"`
		}
		if json.Unmarshal(readBody(r), &input) != nil || !uuidPattern.MatchString(input.TargetID) {
			writeDetail(w, 422, "target_id 或关联请求无效", nil)
			return
		}
		var link store.WikiObject
		link, err = s.store.CreateExtraWorkItemLink(ctx, principal, item.ID, input.TargetID, input.LinkType)
		if err == nil {
			writeJSON(w, 201, link)
		}
	case http.MethodDelete:
		link := r.PathValue("link_id")
		if !uuidPattern.MatchString(link) {
			writeFieldErrors(w, uuidField(pathLoc("link_id"), link))
			return
		}
		err = s.store.DeleteExtraWorkItemLink(ctx, principal, item.ID, link)
		if err == nil {
			w.WriteHeader(204)
		}
	}
	if err != nil {
		s.writeWorkItemError(w, err)
	}
}
