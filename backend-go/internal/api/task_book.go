package api

// F2 (§4.2): GET /api/v1/work-items/{id}/task-book
//
// Read-only Markdown export. An item the caller may not see answers 404 (not
// 403), a mismatched ?revision answers 409, and nothing is written.

import (
	"errors"
	"net/http"
	"strconv"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

const (
	taskBookRevisionConflict = "导出要求的版本与当前不一致，请刷新后重试"
	taskBookNotFound         = "事项不存在"
)

func (s *Server) workItemTaskBook(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	id := r.PathValue("id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("work_item_id"), id))
		return
	}

	item, err := s.store.WorkItemByID(r.Context(), id)
	if err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeDetail(w, http.StatusNotFound, taskBookNotFound, nil)
			return
		}
		s.writeWorkItemError(w, err)
		return
	}
	if err := store.EnsureWorkItemAccess(r.Context(), s.poolQuerier(), user.ID, user.Role == "admin", item, "view"); err != nil {
		// The export is read-only, so an invisible item must not be confirmed.
		writeDetail(w, http.StatusNotFound, taskBookNotFound, nil)
		return
	}

	if raw := r.URL.Query().Get("revision"); raw != "" {
		revision, err := strconv.Atoi(raw)
		if err != nil || revision < 1 {
			writeDetail(w, http.StatusUnprocessableEntity, "revision 必须是大于 0 的整数", nil)
			return
		}
		if revision != item.Revision {
			writeDetail(w, http.StatusConflict, taskBookRevisionConflict, nil)
			return
		}
	}

	book, err := s.store.LoadTaskBook(r.Context(), id)
	if err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeDetail(w, http.StatusNotFound, taskBookNotFound, nil)
			return
		}
		s.writeWorkItemError(w, err)
		return
	}

	w.Header().Set("Content-Type", "text/markdown; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write([]byte(store.RenderTaskBook(book)))
}
