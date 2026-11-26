package api

import (
	"encoding/json"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"net/http"
	"strings"
)

// RegisterWikiRoutes registers wiki space and page operations.
func (s *Server) RegisterWikiRoutes(mux *http.ServeMux) {
	routes := map[string]string{
		"GET /api/v1/wiki/spaces": "spaces-list", "POST /api/v1/wiki/spaces": "spaces-create", "GET /api/v1/wiki/spaces/{space_id}": "spaces-get", "PUT /api/v1/wiki/spaces/{space_id}": "spaces-update", "DELETE /api/v1/wiki/spaces/{space_id}": "spaces-delete",
		"GET /api/v1/wiki/pages": "pages-list", "GET /api/v1/wiki/pages/tree": "pages-tree", "POST /api/v1/wiki/pages": "pages-create", "GET /api/v1/wiki/pages/{page_id}": "pages-get", "PUT /api/v1/wiki/pages/{page_id}": "pages-update", "DELETE /api/v1/wiki/pages/{page_id}": "pages-delete",
		"GET /api/v1/wiki/pages/{page_id}/versions": "versions-list", "GET /api/v1/wiki/pages/{page_id}/versions/{version_id}": "versions-get", "GET /api/v1/wiki/pages/{page_id}/comments": "comments-list", "POST /api/v1/wiki/pages/{page_id}/comments": "comments-create", "DELETE /api/v1/wiki/comments/{comment_id}": "comments-delete", "GET /api/v1/wiki/search": "search",
	}
	for route, op := range routes {
		mux.HandleFunc(route, func(w http.ResponseWriter, r *http.Request) { s.wikiRequest(w, r, op) })
	}
}

// wikiBody validates the fields declared by the Python request models and ignores unknown fields.
func wikiBody(w http.ResponseWriter, r *http.Request, fields, required string) (store.WikiObject, bool) {
	raw, err := decodeRawObject(readBody(r))
	if err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return nil, false
	}
	if raw == nil {
		writeFieldErrors(w, fieldError{Type: "model_attributes_type", Loc: []any{"body"}, Msg: "Input should be a valid dictionary or object to extract fields from"})
		return nil, false
	}
	out := store.WikiObject{}
	for _, f := range strings.Fields(required) {
		if _, ok := raw[f]; !ok {
			writeFieldErrors(w, missingField("body", f))
			return nil, false
		}
	}
	for _, f := range strings.Fields(fields) {
		v, ok := raw[f]
		if !ok {
			continue
		}
		if isNull(v) {
			if strings.Contains(" "+required+" ", " "+f+" ") {
				writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc(f), Msg: "Input should be a valid string", Input: json.RawMessage(v)})
				return nil, false
			}
			out[f] = nil
			continue
		}
		if f == "sort_order" {
			n, valid := customFieldInt(v)
			if !valid {
				writeFieldErrors(w, fieldError{Type: "int_parsing", Loc: bodyLoc(f), Msg: "Input should be a valid integer", Input: json.RawMessage(v)})
				return nil, false
			}
			out[f] = n
			continue
		}
		var text string
		if json.Unmarshal(v, &text) != nil {
			writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc(f), Msg: "Input should be a valid string", Input: json.RawMessage(v)})
			return nil, false
		}
		if strings.HasSuffix(f, "_id") && !uuidPattern.MatchString(text) {
			writeFieldErrors(w, uuidField(bodyLoc(f), text))
			return nil, false
		}
		out[f] = text
	}
	return out, true
}

// wikiRequest dispatches wiki operations after validating route parameters and request fields, using the caller's identity for store access.
func (s *Server) wikiRequest(w http.ResponseWriter, r *http.Request, op string) {
	u, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	b := store.WikiObject{}
	id, child := "", ""
	for _, name := range []string{"space_id", "page_id", "comment_id", "version_id"} {
		v := r.PathValue(name)
		if v == "" {
			continue
		}
		if !uuidPattern.MatchString(v) {
			writeFieldErrors(w, uuidField(pathLoc(name), v))
			return
		}
		if name == "version_id" {
			child = v
		} else {
			id = v
		}
	}
	fields, required := "", ""
	switch op {
	case "spaces-create":
		fields = "project_id name description icon"
		required = "project_id name"
	case "spaces-update":
		fields = "name description icon"
	case "pages-create":
		fields = "space_id parent_id title content"
		required = "space_id title"
	case "pages-update":
		fields = "title content parent_id sort_order edit_summary"
	case "comments-create":
		fields = "content parent_id"
		required = "content"
	}
	if fields != "" {
		var ok bool
		b, ok = wikiBody(w, r, fields, required)
		if !ok {
			return
		}
	}
	qfields := []string{}
	switch op {
	case "spaces-list", "search":
		qfields = append(qfields, "project_id")
	case "pages-list", "pages-tree":
		qfields = append(qfields, "space_id")
	}
	if op == "search" {
		qfields = append(qfields, "q")
	}
	for _, f := range qfields {
		v := r.URL.Query().Get(f)
		if !r.URL.Query().Has(f) {
			writeFieldErrors(w, missingField("query", f))
			return
		}
		if f == "q" {
			if len(v) == 0 {
				writeFieldErrors(w, fieldError{Type: "string_too_short", Loc: queryLoc(f), Msg: "String should have at least 1 character", Input: v})
				return
			}
		} else if !uuidPattern.MatchString(v) {
			writeFieldErrors(w, uuidField(queryLoc(f), v))
			return
		}
		b[f] = v
		if f == "space_id" {
			id = v
		}
	}
	out, err := s.store.Wiki(r.Context(), principal(u), op, id, child, b)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	status := 200
	if strings.HasSuffix(op, "-create") {
		status = 201
	}
	if strings.HasSuffix(op, "-delete") {
		w.WriteHeader(204)
		return
	}
	writeJSON(w, status, out)
}
