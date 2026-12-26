package api

import (
	"encoding/json"
	"errors"
	"net/http"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterProjectTemplatesRoutes registers project template collection and detail endpoints.
func (s *Server) RegisterProjectTemplatesRoutes(mux *http.ServeMux) {
	const base = "/api/v1/project-templates"
	mux.HandleFunc("GET "+base+"/{$}", s.listProjectTemplates)
	mux.HandleFunc("POST "+base+"/{$}", s.projectTemplate)
	for _, method := range []string{"GET", "PUT", "DELETE"} {
		mux.HandleFunc(method+" "+base+"/{template_id}", s.projectTemplate)
	}
	mux.HandleFunc("POST /api/v1/projects/preview-template", s.previewProjectTemplate)
}

// previewProjectTemplate returns what a project template would create without
// writing anything. It only requires an authenticated user.
func (s *Server) previewProjectTemplate(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.projectCRUDUser(w, r); !ok {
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
	id, ok := projectCRUDUUID(text)
	if !ok {
		writeFieldErrors(w, uuidField(bodyLoc("template_id"), text))
		return
	}
	result, err := s.store.PreviewProjectTemplate(r.Context(), id)
	if errors.Is(err, store.ErrTemplateUnavailable) {
		writeFieldErrors(w, invalidValue(bodyLoc("template_id"), nil, "项目模板不存在或已停用"))
		return
	}
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	writeJSON(w, 200, result)
}

func (s *Server) listProjectTemplates(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.projectCRUDUser(w, r); !ok {
		return
	}
	active := true
	if r.URL.Query().Has("active_only") {
		value := r.URL.Query().Get("active_only")
		switch strings.ToLower(value) {
		case "0", "off", "f", "false", "n", "no":
			active = false
		case "1", "on", "t", "true", "y", "yes":
		default:
			writeFieldErrors(w, fieldError{Type: "bool_parsing", Loc: queryLoc("active_only"), Msg: "Input should be a valid boolean, unable to interpret input", Input: value})
			return
		}
	}
	result, err := s.store.ListProjectTemplates(r.Context(), active)
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	writeJSON(w, 200, result)
}

// projectTemplate dispatches template operations and applies the operation-specific input and access checks.
func (s *Server) projectTemplate(w http.ResponseWriter, r *http.Request) {
	user, ok := s.projectCRUDUser(w, r)
	if !ok {
		return
	}
	var id string
	if r.Method != http.MethodPost {
		id, ok = projectCRUDPath(w, r, "template_id")
		if !ok {
			return
		}
	}
	var data store.ProjectTemplateInput
	if r.Method == http.MethodPost || r.Method == http.MethodPut {
		var fields map[string]json.RawMessage
		if err := json.NewDecoder(r.Body).Decode(&fields); err != nil || fields == nil {
			writeFieldErrors(w, fieldError{Type: "model_attributes_type", Loc: []any{"body"}, Msg: "Input should be a valid dictionary or object to extract fields from"})
			return
		}
		if r.Method == http.MethodPost {
			delete(fields, "is_active")
			if _, exists := fields["name"]; !exists {
				writeFieldErrors(w, missingField("body", "name"))
				return
			}
			for _, name := range []string{"name", "template_type"} {
				if string(fields[name]) == "null" {
					writeFieldErrors(w, fieldError{Type: "string_type", Loc: []any{"body", name}, Msg: "Input should be a valid string"})
					return
				}
			}
		}
		raw, _ := json.Marshal(fields)
		if err := json.Unmarshal(raw, &data); err != nil {
			var mismatch *json.UnmarshalTypeError
			if errors.As(err, &mismatch) {
				kind, msg := "string_type", "Input should be a valid string"
				switch mismatch.Type.Kind().String() {
				case "map":
					kind, msg = "dict_type", "Input should be a valid dictionary"
				case "bool":
					kind, msg = "bool_type", "Input should be a valid boolean"
				}
				var input any
				_ = json.Unmarshal(fields[mismatch.Field], &input)
				writeFieldErrors(w, fieldError{Type: kind, Loc: []any{"body", mismatch.Field}, Msg: msg, Input: input})
				return
			}
			s.projectCRUDError(w, err)
			return
		}
	}
	if r.Method != http.MethodGet && user.Role != "admin" {
		writeDetail(w, 403, "需要管理员权限", nil)
		return
	}
	var result json.RawMessage
	var err error
	status := 200
	switch r.Method {
	case http.MethodGet:
		result, err = s.store.GetProjectTemplate(r.Context(), id)
	case http.MethodPost:
		status = 201
		result, err = s.store.CreateProjectTemplate(r.Context(), data)
	case http.MethodPut:
		result, err = s.store.UpdateProjectTemplate(r.Context(), id, data)
	case http.MethodDelete:
		status = 204
		err = s.store.DeleteProjectTemplate(r.Context(), id)
	}
	if errors.Is(err, store.ErrNotFound) {
		writeDetail(w, 404, "模板不存在", nil)
		return
	}
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	if status == 204 {
		w.WriteHeader(status)
		return
	}
	writeJSON(w, status, result)
}
