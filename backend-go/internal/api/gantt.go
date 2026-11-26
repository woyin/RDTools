package api

import (
	"encoding/json"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"net/http"
	"strings"
)

// RegisterGanttRoutes registers /api/v1/gantt task, dependency, timeline, migration report and task reorder routes.
func (s *Server) RegisterGanttRoutes(mux *http.ServeMux) {
	routes := map[string]string{"GET /api/v1/gantt/projects/{project_id}/tasks": "list", "POST /api/v1/gantt/tasks": "create", "GET /api/v1/gantt/tasks/{task_id}": "get", "PUT /api/v1/gantt/tasks/{task_id}": "update", "DELETE /api/v1/gantt/tasks/{task_id}": "delete", "GET /api/v1/gantt/projects/{project_id}/dependencies": "dependencies", "GET /api/v1/gantt/projects/{project_id}/timeline": "timeline", "GET /api/v1/gantt/projects/{project_id}/migration-report": "report", "PUT /api/v1/gantt/projects/reorder-tasks": "reorder", "POST /api/v1/gantt/dependencies": "dependency-create", "DELETE /api/v1/gantt/dependencies/{dep_id}": "dependency-delete"}
	for route, op := range routes {
		mux.HandleFunc(route, func(w http.ResponseWriter, r *http.Request) { s.ganttRequest(w, r, op) })
	}
}
func (s *Server) ganttRequest(w http.ResponseWriter, r *http.Request, op string) {
	user, f := s.currentUser(r)
	if f != nil {
		writeDetail(w, f.status, f.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	id := ""
	for _, name := range []string{"project_id", "task_id", "dep_id"} {
		if v := r.PathValue(name); v != "" {
			if !uuidPattern.MatchString(v) {
				writeFieldErrors(w, uuidField(pathLoc(name), v))
				return
			}
			id = v
		}
	}
	b := store.WikiObject{}
	if op == "create" || op == "update" || op == "reorder" || op == "dependency-create" {
		if !ganttDecodeBody(w, r, op, b) {
			return
		}
	}
	var out any
	var err error
	if strings.HasPrefix(op, "dependency-") {
		out, err = s.store.GanttDependency(r.Context(), principal(user), op, id, b)
	} else {
		out, err = s.store.Gantt(r.Context(), principal(user), op, id, b)
	}
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if op == "dependency-delete" {
		w.WriteHeader(204)
		return
	}
	status := 200
	if op == "create" || op == "dependency-create" {
		status = 201
	}
	writeJSON(w, status, out)
}

func ganttDecodeBody(w http.ResponseWriter, r *http.Request, op string, b store.WikiObject) bool {
	raw, err := decodeRawObject(readBody(r))
	if err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return false
	}
	if raw == nil {
		writeFieldErrors(w, fieldError{Type: "model_attributes_type", Loc: []any{"body"}, Msg: "Input should be a valid dictionary or object to extract fields from"})
		return false
	}
	fields := "project_id parent_id title description task_type status assignee_id start_date end_date progress sort_order color linked_entity_type linked_entity_id"
	required := ""
	if op == "create" {
		required = "project_id title"
	}
	if op == "dependency-create" {
		fields = "predecessor_id successor_id dep_type lag_days"
		required = "predecessor_id successor_id"
	}
	if op == "reorder" {
		fields = "items"
		required = "items"
	}
	for _, name := range strings.Fields(required) {
		if _, ok := raw[name]; !ok {
			writeFieldErrors(w, missingField("body", name))
			return false
		}
	}
	if !ganttDecodeFields(w, raw, b, op, fields, required) {
		return false
	}
	if op == "create" {
		if _, ok := b["sort_order"]; !ok {
			b["sort_order"] = 0
		}
	}
	if op == "dependency-create" {
		if _, ok := b["dep_type"]; !ok {
			b["dep_type"] = "finish_to_start"
		}
		if _, ok := b["lag_days"]; !ok {
			b["lag_days"] = float64(0)
		}
	}
	return true
}

// ganttDecodeFields preserves explicit nulls where the operation permits them.
func ganttDecodeFields(w http.ResponseWriter, raw map[string]json.RawMessage, b store.WikiObject, op, fields, required string) bool {
	for _, name := range strings.Fields(fields) {
		v, ok := raw[name]
		if !ok {
			continue
		}
		var value any
		if json.Unmarshal(v, &value) != nil {
			return false
		}
		if value == nil {
			nonnull := required
			if op == "create" {
				nonnull += " task_type status progress sort_order"
			}
			if op == "dependency-create" {
				nonnull += " dep_type lag_days"
			}
			if strings.Contains(" "+nonnull+" ", " "+name+" ") {
				writeFieldErrors(w, fieldError{Type: "value_error", Loc: bodyLoc(name), Msg: "Input should not be null"})
				return false
			}
			b[name] = nil
			continue
		}
		switch name {
		case "progress":
			n, ok := customFieldFloat(v)
			value = n
			if !ok || n < 0 || n > 1 {
				writeFieldErrors(w, fieldError{Type: "value_error", Loc: bodyLoc(name), Msg: "Progress must be between 0 and 1"})
				return false
			}
		case "sort_order", "lag_days":
			n, ok := customFieldInt(v)
			value = float64(n)
			if !ok {
				writeFieldErrors(w, fieldError{Type: "int_parsing", Loc: bodyLoc(name), Msg: "Input should be a valid integer"})
				return false
			}
		case "items":
			if !ganttValidateReorderItems(w, name, value) {
				return false
			}
		default:
			text, ok := value.(string)
			if !ok {
				writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc(name), Msg: "Input should be a valid string"})
				return false
			}
			if strings.HasSuffix(name, "_id") && !uuidPattern.MatchString(text) {
				writeFieldErrors(w, uuidField(bodyLoc(name), text))
				return false
			}
		}
		b[name] = value
	}
	return true
}

func ganttValidateReorderItems(w http.ResponseWriter, name string, value any) bool {
	items, ok := value.([]any)
	if !ok {
		writeFieldErrors(w, fieldError{Type: "list_type", Loc: bodyLoc(name), Msg: "Input should be a valid list"})
		return false
	}
	for i, entry := range items {
		item, valid := entry.(map[string]any)
		if !valid {
			writeFieldErrors(w, fieldError{Type: "model_attributes_type", Loc: []any{"body", "items", i}, Msg: "Input should be a valid dictionary"})
			return false
		}
		for _, field := range []string{"id", "sort_order"} {
			v, present := item[field]
			if !present {
				writeFieldErrors(w, fieldError{Type: "missing", Loc: []any{"body", "items", i, field}, Msg: "Field required"})
				return false
			}
			if field == "id" {
				text, valid := v.(string)
				if !valid || !uuidPattern.MatchString(text) {
					writeFieldErrors(w, uuidField([]any{"body", "items", i, field}, text))
					return false
				}
			} else {
				encoded, _ := json.Marshal(v)
				if _, valid := customFieldInt(encoded); !valid {
					writeFieldErrors(w, fieldError{Type: "int_parsing", Loc: []any{"body", "items", i, field}, Msg: "Input should be a valid integer"})
					return false
				}
			}
		}
	}
	return true
}
