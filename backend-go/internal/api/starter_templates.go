package api

import (
	"encoding/json"
	"net/http"
)

func (s *Server) starterTemplates(w http.ResponseWriter, r *http.Request) {
	p, id, ok := s.projectCRUDIdentity(w, r)
	if !ok {
		return
	}
	if r.Method == http.MethodGet {
		result, err := s.store.StarterTemplates(r.Context(), p, id)
		if err != nil {
			s.projectCRUDError(w, err)
			return
		}
		writeJSON(w, 200, result)
		return
	}
	raw, ok := projectCRUDObject(w, r)
	if !ok {
		return
	}
	value, exists := raw["template_id"]
	if !exists {
		writeFieldErrors(w, missingField("body", "template_id"))
		return
	}
	var text string
	if isNull(value) || json.Unmarshal(value, &text) != nil {
		writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc("template_id"), Msg: "Input should be a valid string"})
		return
	}
	templateID, ok := projectCRUDUUID(text)
	if !ok {
		writeFieldErrors(w, uuidField(bodyLoc("template_id"), text))
		return
	}
	result, err := s.store.ApplyStarterTemplate(r.Context(), p, id, templateID)
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	writeJSON(w, 200, result)
}
