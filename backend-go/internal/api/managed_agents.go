package api

import (
	"encoding/json"
	"fmt"
	"net/http"
	"regexp"
	"strings"
	"unicode/utf8"
)

var managedAgentUsername = regexp.MustCompile(`^[a-z0-9_-]+$`)

// createManagedAgent validates and provisions a managed agent for a system administrator, accumulating field errors before calling storage.
func (s *Server) createManagedAgent(w http.ResponseWriter, r *http.Request) {
	actor, ok := s.requireAdmin(w, r)
	if !ok {
		return
	}
	raw, ok := projectCRUDObject(w, r)
	if !ok {
		return
	}
	values := map[string]string{}
	errs := []fieldError{}
	for _, field := range []string{"username", "agent_name"} {
		value, exists := raw[field]
		if !exists {
			errs = append(errs, missingField("body", field))
			continue
		}
		var text *string
		if json.Unmarshal(value, &text) != nil || text == nil {
			errs = append(errs, fieldError{Type: "string_type", Loc: bodyLoc(field), Msg: "Input should be a valid string"})
			continue
		}
		values[field] = *text
		min, max := 2, 100
		if field == "username" {
			min, max = 3, 50
		}
		length := utf8.RuneCountInString(*text)
		if length < min {
			errs = append(errs, fieldError{Type: "string_too_short", Loc: bodyLoc(field), Msg: fmt.Sprintf("String should have at least %d characters", min)})
		} else if length > max {
			errs = append(errs, fieldError{Type: "string_too_long", Loc: bodyLoc(field), Msg: fmt.Sprintf("String should have at most %d characters", max)})
		} else if field == "username" && !managedAgentUsername.MatchString(*text) {
			errs = append(errs, patternField(bodyLoc(field), *text, `^[a-z0-9_-]+$`))
		}
	}
	var fullName *string
	if value, present := raw["full_name"]; present {
		if json.Unmarshal(value, &fullName) != nil {
			errs = append(errs, fieldError{Type: "string_type", Loc: bodyLoc("full_name"), Msg: "Input should be a valid string"})
		}
	}
	lists, errs := managedAgentDecodeScopes(raw, errs)
	if len(errs) > 0 {
		writeFieldErrors(w, errs...)
		return
	}
	result, err := s.store.CreateManagedAgent(r.Context(), actor.ID, values["username"], values["agent_name"], fullName, lists["project_ids"], lists["tool_scopes"])
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 201, result)
}
func (s *Server) deactivateManagedAgent(w http.ResponseWriter, r *http.Request) {
	actor, ok := s.requireAdmin(w, r)
	if !ok {
		return
	}
	id, valid := projectCRUDUUID(r.PathValue("agent_id"))
	if !valid {
		writeFieldErrors(w, uuidField(pathLoc("agent_id"), r.PathValue("agent_id")))
		return
	}
	raw := strings.TrimSpace(string(readBody(r)))
	if raw != "" && raw != "null" {
		var object map[string]json.RawMessage
		if err := json.Unmarshal([]byte(raw), &object); err != nil {
			writeFieldErrors(w, malformedJSON(err))
			return
		}
		if value, exists := object["reason"]; exists {
			var reason *string
			if json.Unmarshal(value, &reason) != nil {
				writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc("reason"), Msg: "Input should be a valid string"})
				return
			}
		}
	}
	result, err := s.store.DeactivateManagedAgent(r.Context(), actor.ID, id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, result)
}

func managedAgentDecodeScopes(raw map[string]json.RawMessage, errs []fieldError) (map[string][]string, []fieldError) {
	lists := map[string][]string{}
	for _, field := range []string{"project_ids", "tool_scopes"} {
		lists[field] = []string{}
		value, present := raw[field]
		if !present {
			continue
		}
		var items []json.RawMessage
		if json.Unmarshal(value, &items) != nil || items == nil {
			errs = append(errs, fieldError{Type: "list_type", Loc: bodyLoc(field), Msg: "Input should be a valid list"})
			continue
		}
		for index, item := range items {
			var text *string
			loc := []any{"body", field, index}
			if json.Unmarshal(item, &text) != nil || text == nil {
				typ, msg := "string_type", "Input should be a valid string"
				if field == "project_ids" {
					typ, msg = "uuid_type", "UUID input should be a string, bytes or UUID object"
				}
				errs = append(errs, fieldError{Type: typ, Loc: loc, Msg: msg})
				continue
			}
			if field == "project_ids" {
				canonical, valid := projectCRUDUUID(*text)
				if !valid {
					errs = append(errs, uuidField(loc, *text))
					continue
				}
				*text = canonical
			}
			lists[field] = append(lists[field], *text)
		}
	}
	return lists, errs
}
