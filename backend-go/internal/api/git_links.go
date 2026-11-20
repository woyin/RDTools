package api

import (
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"net/http"
)

type gitWorkItemLinkResponse struct {
	ID              string  `json:"id"`
	LinkType        string  `json:"link_type"`
	ExternalID      string  `json:"external_id"`
	Title           string  `json:"title"`
	URL             *string `json:"url"`
	Branch          *string `json:"branch"`
	Author          *string `json:"author"`
	IntegrationID   string  `json:"integration_id"`
	IntegrationName string  `json:"integration_name"`
	Provider        string  `json:"provider"`
	CreatedAt       string  `json:"created_at"`
}

func (s *Server) listWorkItemGitLinks(w http.ResponseWriter, r *http.Request) {
	item, _, ok := s.loadWorkItem(w, r, r.PathValue("work_item_id"), authz.ActionView)
	if !ok {
		return
	}
	response := []gitWorkItemLinkResponse{}
	if item.ProjectID != nil {
		links, err := s.store.GitWorkItemLinks(r.Context(), item.ID, *item.ProjectID)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		for _, l := range links {
			response = append(response, gitWorkItemLinkResponse{l.ID, l.LinkType, l.ExternalID, l.Title, l.URL, l.Branch, l.Author, l.IntegrationID, l.IntegrationName, l.Provider, pythonDateTime(l.CreatedAt)})
		}
	}
	writeJSON(w, 200, map[string]any{"links": response})
}
