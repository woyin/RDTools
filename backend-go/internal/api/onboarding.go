package api

import (
	"encoding/json"
	"net/http"
)

func (s *Server) onboarding(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	if r.Method == http.MethodGet {
		result, err := s.store.Onboarding(r.Context(), principal(user))
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		writeJSON(w, 200, result)
		return
	}
	raw, ok := projectCRUDObject(w, r)
	if !ok {
		return
	}
	value, exists := raw["visible"]
	if !exists {
		writeFieldErrors(w, missingField("body", "visible"))
		return
	}
	var visible *bool
	if json.Unmarshal(value, &visible) != nil || visible == nil {
		writeFieldErrors(w, fieldError{Type: "bool_parsing", Loc: bodyLoc("visible"), Msg: "Input should be a valid boolean, unable to interpret input"})
		return
	}
	result, err := s.store.UpdateOnboarding(r.Context(), principal(user), *visible)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, result)
}
