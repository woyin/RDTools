package api

import (
	"encoding/json"
	"net/http"
)

// RegisterDashboardRoutes registers /api/v1/dashboards routes for dashboards, widgets and widget data.
func (s *Server) RegisterDashboardRoutes(mux *http.ServeMux) {
	for _, pattern := range []string{"POST /api/v1/dashboards/{$}", "GET /api/v1/dashboards/{$}", "GET /api/v1/dashboards/{dashboard_id}", "PUT /api/v1/dashboards/{dashboard_id}", "DELETE /api/v1/dashboards/{dashboard_id}", "POST /api/v1/dashboards/{dashboard_id}/widgets", "GET /api/v1/dashboards/{dashboard_id}/widgets", "PUT /api/v1/dashboards/{dashboard_id}/widgets/{widget_id}", "DELETE /api/v1/dashboards/{dashboard_id}/widgets/{widget_id}", "GET /api/v1/dashboards/{dashboard_id}/widgets/{widget_id}/data"} {
		mux.HandleFunc(pattern, s.dashboardRequest)
	}
}

// dashboardRequest dispatches authenticated dashboard and widget requests. A query project_id takes precedence over the body value.
func (s *Server) dashboardRequest(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	id, widget := r.PathValue("dashboard_id"), r.PathValue("widget_id")
	for _, value := range []struct{ k, v string }{{"dashboard_id", id}, {"widget_id", widget}} {
		if value.v != "" && !uuidPattern.MatchString(value.v) {
			writeFieldErrors(w, uuidField(pathLoc(value.k), value.v))
			return
		}
	}
	body := map[string]any{}
	if r.Method == "POST" || r.Method == "PUT" {
		if !dashboardValidateBody(w, r, id, &body) {
			return
		}
	}
	var project *string
	if value, ok := body["project_id"].(string); ok {
		project = &value
	}
	if r.URL.Query().Has("project_id") {
		value := r.URL.Query().Get("project_id")
		project = &value
	}
	if project != nil && !uuidPattern.MatchString(*project) {
		writeFieldErrors(w, uuidField(queryLoc("project_id"), *project))
		return
	}
	var result any
	var err error
	status := 200
	switch {
	case id == "" && r.Method == "GET":
		result, err = s.store.DashboardList(r.Context(), principal(user), project)
	case id == "":
		result, err = s.store.DashboardCreate(r.Context(), principal(user), body)
		status = 201
	case widget != "" && r.URL.Path[len(r.URL.Path)-5:] == "/data":
		result, err = s.store.DashboardWidgetData(r.Context(), user.ID, id, widget)
	case r.Method == "GET":
		var d map[string]any
		d, err = s.store.DashboardGet(r.Context(), user.ID, id)
		result = d
		if err == nil && r.URL.Path[len(r.URL.Path)-8:] == "/widgets" {
			result = d["widgets"]
		}
	default:
		if r.Method == "POST" {
			widget = "new"
			status = 201
		}
		result, err = s.store.DashboardMutate(r.Context(), user.ID, id, widget, r.Method, body)
		if r.Method == "DELETE" {
			status = 204
		}
	}
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if status == 204 {
		w.WriteHeader(status)
		return
	}
	writeJSON(w, status, result)
}

// dashboardValidateBody checks required and non-null creation fields before validating widget fields.
func dashboardValidateBody(w http.ResponseWriter, r *http.Request, id string, target *map[string]any) bool {
	if err := json.Unmarshal(readBody(r), target); err != nil || *target == nil {
		writeFieldErrors(w, fieldError{Type: "dict_type", Loc: []any{"body"}, Msg: "Input should be a valid dictionary", Input: nil})
		return false
	}
	body := *target
	required := ""
	if r.Method == "POST" {
		required = "name"
		if id != "" {
			required = "title"
		}
		if _, exists := body[required]; !exists {
			writeFieldErrors(w, missingField("body", required))
			return false
		}
	}
	if r.Method == "POST" {
		for _, key := range []string{required, "widget_type", "position_x", "position_y", "width", "height", "is_shared"} {
			if value, exists := body[key]; exists && value == nil {
				writeFieldErrors(w, fieldError{Type: "value_error", Loc: []any{"body", key}, Msg: "Input must not be null", Input: nil})
				return false
			}
		}
	}
	if value, exists := body["project_id"]; exists && value != nil {
		if _, ok := value.(string); !ok {
			writeFieldErrors(w, fieldError{Type: "uuid_type", Loc: []any{"body", "project_id"}, Msg: "UUID input should be a string, bytes or UUID object", Input: value})
			return false
		}
	}
	if value, exists := body["is_shared"]; exists && value != nil {
		if _, ok := value.(bool); !ok {
			writeFieldErrors(w, fieldError{Type: "bool_parsing", Loc: []any{"body", "is_shared"}, Msg: "Input should be a valid boolean", Input: value})
			return false
		}
	}

	return dashboardValidateWidgetFields(w, body)
}

func dashboardValidateWidgetFields(w http.ResponseWriter, body map[string]any) bool {
	for _, key := range []string{"name", "title", "layout", "config", "widget_type"} {
		if value, present := body[key]; present && value != nil {
			if _, ok := value.(string); !ok {
				writeFieldErrors(w, fieldError{Type: "string_type", Loc: []any{"body", key}, Msg: "Input should be a valid string", Input: value})
				return false
			}
		}
	}
	if value, present := body["widget_type"]; present && value != nil {
		valid := false
		for _, kind := range []string{"chart_number", "chart_line", "chart_bar", "chart_pie", "chart_area", "list_recent", "chart_burndown", "custom_query"} {
			if value == kind {
				valid = true
			}
		}
		if !valid {
			writeFieldErrors(w, fieldError{Type: "enum", Loc: []any{"body", "widget_type"}, Msg: "Input should be a valid widget type", Input: value})
			return false
		}
	}
	for _, key := range []string{"position_x", "position_y", "width", "height"} {
		if v, present := body[key]; present && v != nil {
			n, ok := v.(float64)
			if !ok || n != float64(int(n)) {
				writeFieldErrors(w, fieldError{Type: "int_parsing", Loc: []any{"body", key}, Msg: "Input should be a valid integer", Input: v})
				return false
			}
		}
	}
	return true
}
