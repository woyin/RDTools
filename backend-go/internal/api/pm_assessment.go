package api

import (
	"encoding/json"
	"errors"
	"io"
	"math"
	"net/http"
	"slices"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// RegisterPMAssessmentRoutes registers assessment template, dimension, and record endpoints.
func (s *Server) RegisterPMAssessmentRoutes(mux *http.ServeMux) {
	const base = "/api/v1/pm-assessment"
	for _, route := range []string{
		"GET /templates", "POST /templates", "POST /templates/default", "GET /templates/{template_id}", "PUT /templates/{template_id}", "DELETE /templates/{template_id}",
		"POST /templates/{template_id}/dimensions", "PUT /templates/{template_id}/dimensions/{dimension_id}", "DELETE /templates/{template_id}/dimensions/{dimension_id}",
		"GET /records", "POST /records", "GET /records/{record_id}", "PUT /records/{record_id}", "DELETE /records/{record_id}",
		"POST /records/{record_id}/auto-score", "PUT /records/{record_id}/dimensions/{dimension_id}/manual-score", "GET /ranking", "GET /dashboard",
	} {
		method, path, _ := strings.Cut(route, " ")
		handler := s.pmRecords
		if strings.HasPrefix(path, "/templates") {
			handler = s.pmTemplates
		}
		mux.HandleFunc(method+" "+base+path, handler)
	}
}

var pmDimensionTypes = map[string]string{"name": "string", "category": "string", "weight": "number", "description": "string", "auto_score_rule": "string", "sort_order": "integer"}

func pmBody(w http.ResponseWriter, r *http.Request, optional bool) (map[string]any, bool) {
	var fields map[string]any
	dec := json.NewDecoder(r.Body)
	dec.UseNumber()
	err := dec.Decode(&fields)
	if errors.Is(err, io.EOF) && optional {
		return map[string]any{}, true
	}
	if err != nil || fields == nil {
		writeFieldErrors(w, fieldError{Type: "model_attributes_type", Loc: []any{"body"}, Msg: "Input should be a valid dictionary or object to extract fields from"})
		return nil, false
	}
	return fields, true
}

// pmFields validates and coerces allowed assessment fields, reporting errors at the supplied location.
func pmFields(w http.ResponseWriter, in map[string]any, types map[string]string, required []string, loc []any) (map[string]any, bool) {
	out := make(map[string]any)
	for _, key := range required {
		if _, ok := in[key]; !ok {
			writeFieldErrors(w, fieldError{Type: "missing", Loc: append(append([]any{}, loc...), key), Msg: "Field required", Input: in})
			return nil, false
		}
	}
	for key, kind := range types {
		value, has := in[key]
		if !has {
			continue
		}
		if value == nil && !slices.Contains(required, key) {
			out[key] = nil
			continue
		}
		var ok bool
		switch kind {
		case "string", "uuid":
			var text string
			text, ok = value.(string)
			if ok && kind == "uuid" {
				value, ok = projectCRUDUUID(text)
			}
		case "number", "integer":
			if value, ok = pmNumber(value); ok && kind == "integer" {
				number := value.(float64)
				ok = number == math.Trunc(number) && number >= math.MinInt32 && number <= math.MaxInt32
				if ok {
					value = int(number)
				}
			}
		case "boolean":
			_, ok = value.(bool)
		}
		if !ok {
			writeFieldErrors(w, fieldError{Type: "value_error", Loc: append(append([]any{}, loc...), key), Msg: "Input should be a valid " + kind, Input: in[key]})
			return nil, false
		}
		out[key] = value
	}
	return out, true
}

func pmNumber(value any) (float64, bool) {
	switch v := value.(type) {
	case json.Number:
		n, e := v.Float64()
		return n, e == nil && !math.IsInf(n, 0) && !math.IsNaN(n)
	case string:
		return pmNumber(json.Number(v))
	case bool:
		if v {
			return 1, true
		}
		return 0, true
	}
	return 0, false
}

func pmPage(w http.ResponseWriter, r *http.Request) (int, int, bool) {
	skip, problem := readQueryInt(r, "skip", 0, 0, int(^uint(0)>>1))
	if problem != nil {
		writeFieldErrors(w, *problem)
		return 0, 0, false
	}
	limit, problem := readQueryInt(r, "limit", 50, 1, 200)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return 0, 0, false
	}
	return skip, limit, true
}

// pmTemplates serves template and dimension requests and requires an administrator for changes after validating the payload.
func (s *Server) pmTemplates(w http.ResponseWriter, r *http.Request) {
	user, ok := s.projectCRUDUser(w, r)
	if !ok {
		return
	}
	ctx := r.Context()
	template, dimension := r.PathValue("template_id"), r.PathValue("dimension_id")
	if template != "" {
		template, ok = projectCRUDPath(w, r, "template_id")
		if !ok {
			return
		}
	}
	if dimension != "" {
		dimension, ok = projectCRUDPath(w, r, "dimension_id")
		if !ok {
			return
		}
	}
	if r.Method == http.MethodGet {
		if template != "" {
			result, err := s.store.PMTemplate(ctx, template)
			s.pmWrite(w, 200, result, err)
			return
		}
		active, problem := readQueryBool(r, "active_only", false)
		if problem != nil {
			writeFieldErrors(w, *problem)
			return
		}
		skip, limit, ok := pmPage(w, r)
		if !ok {
			return
		}
		result, err := s.store.PMTemplates(ctx, active, skip, limit)
		s.pmWrite(w, 200, result, err)
		return
	}
	standard := strings.HasSuffix(r.URL.Path, "/templates/default")
	isDimension := dimension != "" || strings.HasSuffix(r.URL.Path, "/dimensions")
	data, dimensions, ok := pmTemplateBody(w, r, template, standard, isDimension)
	if !ok {
		return
	}
	if user.Role != "admin" {
		writeDetail(w, 403, "仅管理员可操作考核模板", nil)
		return
	}
	kind, id := "template", template
	if isDimension {
		kind, id = "dimension", dimension
	}
	switch r.Method {
	case http.MethodPost:
		if isDimension {
			result, err := s.store.AddPMDimension(ctx, template, data)
			s.pmWrite(w, 201, result, err)
			return
		}
		if standard {
			data, dimensions = pmStandardTemplate()
		}
		result, err := s.store.CreatePMTemplate(ctx, data, dimensions, standard)
		s.pmWrite(w, 201, result, err)
	case http.MethodPut:
		result, err := s.store.UpdatePMResource(ctx, kind, id, template, data)
		s.pmWrite(w, 200, result, err)
	case http.MethodDelete:
		s.pmWrite(w, 204, nil, s.store.DeletePMResource(ctx, kind, id, template))
	}
}

func pmStandardTemplate() (map[string]any, []map[string]any) {
	template := map[string]any{"name": "项目经理考核标准模板", "description": "包含交付能力、质量管控、流程规范、团队管理、创新改进、风险管控六大维度的综合考核模板", "period_type": "monthly"}
	rules := []struct {
		name, category, rule string
		weight               float64
	}{
		{"交付准时率", "delivery", "on_time_delivery", 2}, {"需求交付率", "delivery", "requirement_completion", 1.5}, {"迭代速率", "delivery", "velocity_trend", 1},
		{"缺陷密度", "quality", "defect_density", 2}, {"测试通过率", "quality", "test_pass_rate", 1.5}, {"代码审查质量", "quality", "code_review_quality", 1},
		{"流程合规度", "process", "process_compliance", 1}, {"团队协作指数", "team", "team_collaboration", 1.5}, {"风险预警响应", "risk_control", "risk_response", 1}, {"创新改进", "innovation", "innovation_improvement", .5},
	}
	dimensions := make([]map[string]any, 0, len(rules))
	for i, rule := range rules {
		dimensions = append(dimensions, map[string]any{"name": rule.name, "category": rule.category, "auto_score_rule": rule.rule, "weight": rule.weight, "sort_order": i + 1})
	}
	return template, dimensions
}

func (s *Server) pmWrite(w http.ResponseWriter, status int, result any, err error) {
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

func pmQuery(r *http.Request, name string) *string {
	values := r.URL.Query()
	if !values.Has(name) {
		return nil
	}
	value := values.Get(name)
	return &value
}

func pmQueryUUID(w http.ResponseWriter, r *http.Request, name string) (*string, bool) {
	value := pmQuery(r, name)
	if value == nil {
		return nil, true
	}
	id, ok := projectCRUDUUID(*value)
	if !ok {
		writeFieldErrors(w, uuidField(queryLoc(name), *value))
		return nil, false
	}
	return &id, true
}

// pmRecords handles assessment record queries and changes, checking project access for project-scoped operations.
func (s *Server) pmRecords(w http.ResponseWriter, r *http.Request) {
	user, ok := s.projectCRUDUser(w, r)
	if !ok {
		return
	}
	ctx := r.Context()
	p := principal(user)
	allowed := func(project, action string) bool {
		if err := s.store.RequireProjectPermission(ctx, p, project, action); err != nil {
			s.projectCRUDError(w, err)
			return false
		}
		return true
	}
	if strings.HasSuffix(r.URL.Path, "/ranking") {
		start, end := pmQuery(r, "period_start"), pmQuery(r, "period_end")
		rows, err := s.store.PMRanking(ctx, start, end)
		s.pmWrite(w, 200, map[string]any{"period_start": start, "period_end": end, "rankings": rows}, err)
		return
	}
	id := r.PathValue("record_id")
	if id == "" {
		s.pmRecordCollection(w, r, allowed)
		return
	}
	id, ok = projectCRUDPath(w, r, "record_id")
	if !ok {
		return
	}
	dimension := r.PathValue("dimension_id")
	if dimension != "" {
		dimension, ok = projectCRUDPath(w, r, "dimension_id")
		if !ok {
			return
		}
	}
	data, days, ok := pmRecordBody(w, r, dimension)
	if !ok {
		return
	}
	project, err := s.store.PMRecordProject(ctx, id)
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	action := authz.ActionView
	switch r.Method {
	case http.MethodPut, http.MethodPost:
		action = authz.ActionEdit
	case http.MethodDelete:
		action = authz.ActionDelete
	}
	if !allowed(project, action) {
		return
	}
	switch r.Method {
	case http.MethodGet:
		result, err := s.store.PMRecord(ctx, id)
		s.pmWrite(w, 200, result, err)
	case http.MethodPut:
		if dimension != "" {
			result, err := s.store.SetPMManualScore(ctx, id, dimension, data["manual_score"].(float64), data["comment"])
			s.pmWrite(w, 200, result, err)
			return
		}
		result, err := s.store.UpdatePMResource(ctx, "record", id, "", data)
		s.pmWrite(w, 200, result, err)
	case http.MethodPost:
		result, err := s.store.AutoScorePMRecord(ctx, id, days)
		s.pmWrite(w, 200, result, err)
	case http.MethodDelete:
		s.pmWrite(w, 204, nil, s.store.DeletePMResource(ctx, "record", id, ""))
	}
}

func pmTemplateBody(w http.ResponseWriter, r *http.Request, template string, standard, isDimension bool) (map[string]any, []map[string]any, bool) {
	var data map[string]any
	var dimensions []map[string]any
	if r.Method != http.MethodDelete && !standard {
		input, ok := pmBody(w, r, false)
		if !ok {
			return nil, nil, false
		}
		var required []string
		if r.Method == http.MethodPost {
			required = []string{"name"}
		}
		fields := pmDimensionTypes
		if !isDimension {
			fields = map[string]string{"name": "string", "description": "string", "period_type": "string"}
			if r.Method == http.MethodPut {
				fields["is_active"] = "boolean"
			}
		}
		data, ok = pmFields(w, input, fields, required, []any{"body"})
		if !ok {
			return nil, nil, false
		}
		if value, has := input["dimensions"]; template == "" && has && value != nil {
			rows, ok := value.([]any)
			if !ok {
				writeFieldErrors(w, fieldError{Type: "list_type", Loc: bodyLoc("dimensions"), Msg: "Input should be a valid list"})
				return nil, nil, false
			}
			for i, row := range rows {
				fields, ok := row.(map[string]any)
				loc := []any{"body", "dimensions", i}
				if !ok {
					writeFieldErrors(w, fieldError{Type: "dict_type", Loc: loc, Msg: "Input should be a valid dictionary"})
					return nil, nil, false
				}
				dim, ok := pmFields(w, fields, pmDimensionTypes, []string{"name"}, loc)
				if !ok {
					return nil, nil, false
				}
				dimensions = append(dimensions, dim)
			}
		}
	}
	return data, dimensions, true
}

func (s *Server) pmRecordCollection(w http.ResponseWriter, r *http.Request, allowed func(project, action string) bool) {
	ctx := r.Context()
	if r.Method == http.MethodPost {
		body, ok := pmBody(w, r, false)
		if !ok {
			return
		}
		fields, ok := pmFields(w, body, map[string]string{"project_id": "uuid", "template_id": "uuid", "pm_user_id": "uuid", "period_start": "string", "period_end": "string"}, []string{"project_id", "template_id", "pm_user_id"}, []any{"body"})
		if !ok {
			return
		}
		if !allowed(fields["project_id"].(string), authz.ActionEdit) {
			return
		}
		result, err := s.store.CreatePMRecord(ctx, fields)
		s.pmWrite(w, 201, result, err)
		return
	}
	project, ok := pmQueryUUID(w, r, "project_id")
	if !ok {
		return
	}
	if strings.HasSuffix(r.URL.Path, "/dashboard") {
		if project != nil && !allowed(*project, authz.ActionView) {
			return
		}
		result, err := s.store.PMDashboard(ctx, project)
		s.pmWrite(w, 200, result, err)
		return
	}
	actor, ok := pmQueryUUID(w, r, "pm_user_id")
	if !ok {
		return
	}
	status := pmQuery(r, "status_")
	statuses := []string{"draft", "in_progress", "completed", "cancelled"}
	if status != nil && !slices.Contains(statuses, *status) {
		writeFieldErrors(w, enumField(queryLoc("status_"), *status, statuses))
		return
	}
	skip, limit, ok := pmPage(w, r)
	if !ok {
		return
	}
	if project != nil && !allowed(*project, authz.ActionView) {
		return
	}
	result, err := s.store.PMRecords(ctx, project, actor, status, skip, limit)
	s.pmWrite(w, 200, result, err)
}

func pmRecordBody(w http.ResponseWriter, r *http.Request, dimension string) (map[string]any, int, bool) {
	var data map[string]any
	days := 30
	if r.Method == http.MethodPut || r.Method == http.MethodPost {
		body, ok := pmBody(w, r, r.Method == http.MethodPost)
		if !ok {
			return nil, 0, false
		}
		spec := map[string]string{"status": "string", "comment": "string", "period_start": "string", "period_end": "string"}
		var required []string
		if dimension != "" {
			spec = map[string]string{"manual_score": "number", "comment": "string"}
			required = []string{"manual_score"}
		}
		if r.Method == http.MethodPost {
			spec = map[string]string{"days": "integer"}
		}
		data, ok = pmFields(w, body, spec, required, []any{"body"})
		if !ok {
			return nil, 0, false
		}
		if value, has := data["days"]; has {
			selected, ok := value.(int)
			if !ok || selected < 1 || selected > 365 {
				writeFieldErrors(w, fieldError{Type: "value_error", Loc: bodyLoc("days"), Msg: "Input should be between 1 and 365", Input: value})
				return nil, 0, false
			}
			days = selected
		}
		if dimension != "" && (data["manual_score"].(float64) < 0 || data["manual_score"].(float64) > 100) {
			writeFieldErrors(w, fieldError{Type: "value_error", Loc: bodyLoc("manual_score"), Msg: "Input should be between 0 and 100", Input: data["manual_score"]})
			return nil, 0, false
		}
	}
	return data, days, true
}
