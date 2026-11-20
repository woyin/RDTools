package api

import (
	"net/http"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func (s *Server) workItemSpecs(w http.ResponseWriter, r *http.Request) {
	action := "edit"
	if r.Method == http.MethodGet {
		action = "view"
	}
	item, user, ok := s.loadWorkItem(w, r, r.PathValue("id"), action)
	if !ok {
		return
	}
	p := store.Principal(user.ID, user.Role == "admin")
	ctx := r.Context()
	var result store.WikiObject
	var err error
	switch r.Method {
	case http.MethodGet:
		result, err = s.store.ExtraSpecSet(ctx, p, item.ID)
	case http.MethodPut:
		var input struct {
			store.ExtraSpecGuard
			Specs []store.ExtraSpecInput `json:"specs"`
		}
		if decodeStrict(readBody(r), &input) != nil {
			writeDetail(w, 422, "规约请求格式无效", nil)
			return
		}
		result, err = s.store.MutateExtraSpecs(ctx, p, item.ID, "", input.ExtraSpecGuard, input.Specs, nil)
	case http.MethodPost:
		rule := r.PathValue("rule_id")
		if !uuidPattern.MatchString(rule) {
			writeFieldErrors(w, uuidField(pathLoc("rule_id"), rule))
			return
		}
		var input struct {
			store.ExtraSpecGuard
			Passed *bool `json:"passed"`
		}
		if decodeStrict(readBody(r), &input) != nil {
			writeDetail(w, 422, "规约确认请求格式无效", nil)
			return
		}
		result, err = s.store.MutateExtraSpecs(ctx, p, item.ID, strings.ToLower(rule), input.ExtraSpecGuard, nil, input.Passed)
	}
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, result)
}
