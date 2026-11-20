package api

import (
	"errors"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"net/http"
)

func (s *Server) getWorkItemByKey(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	key := r.PathValue("key")
	item, err := s.store.WorkItemByKey(r.Context(), key)
	if errors.Is(err, store.ErrNotFound) {
		writeDetail(w, 404, "未找到事项 "+key, nil)
		return
	}
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if err := store.EnsureWorkItemAccess(r.Context(), s.poolQuerier(), user.ID, user.Role == "admin", item, authz.ActionView); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	s.writeWorkItemWithSprint(w, r, 200, item)
}
