package api

import (
	"encoding/json"
	"fmt"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"net/http"
	"strings"
	"unicode/utf8"
)

// RegisterFiveWhysRoutes registers /api/v1/five-whys analysis, step, action and participant routes.
func (s *Server) RegisterFiveWhysRoutes(mux *http.ServeMux) {
	routes := map[string]string{"GET /api/v1/five-whys/projects/{project_id}/analyses": "list", "POST /api/v1/five-whys/analyses": "create", "GET /api/v1/five-whys/analyses/{analysis_id}": "get", "PUT /api/v1/five-whys/analyses/{analysis_id}": "update", "DELETE /api/v1/five-whys/analyses/{analysis_id}": "delete", "POST /api/v1/five-whys/analyses/{analysis_id}/ai-suggest": "suggest", "GET /api/v1/five-whys/projects/{project_id}/summary": "summary"}
	for _, kind := range []string{"whys", "actions", "participants"} {
		param := map[string]string{"whys": "step_id", "actions": "action_id", "participants": "participant_id"}[kind]
		base := "/api/v1/five-whys/analyses/{analysis_id}/" + kind
		routes["POST "+base] = kind + "-create"
		routes["DELETE "+base+"/{"+param+"}"] = kind + "-delete"
		if kind != "participants" {
			routes["PUT "+base+"/{"+param+"}"] = kind + "-update"
		}
	}
	for route, op := range routes {
		mux.HandleFunc(route, func(w http.ResponseWriter, r *http.Request) { s.fiveWhysRequest(w, r, op) })
	}
}

// fiveBody decodes fields allowed by the operation and defaults omitted creation fields.
func fiveBody(w http.ResponseWriter, r *http.Request, op string) (store.WikiObject, bool) {
	raw, err := decodeRawObject(readBody(r))
	if err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return nil, false
	}
	if raw == nil {
		writeFieldErrors(w, fieldError{Type: "model_attributes_type", Loc: []any{"body"}, Msg: "Input should be a valid dictionary or object to extract fields from"})
		return nil, false
	}
	fields, required := "", ""
	switch op {
	case "create":
		fields = "project_id title description problem_statement occurrence_context linked_entity_type linked_entity_id why_steps"
		required = "project_id title problem_statement"
	case "update":
		fields = "title description status problem_statement occurrence_context root_cause_category root_cause_summary"
	case "whys-create":
		fields = "level question answer evidence is_root_cause"
		required = "level question answer"
	case "whys-update":
		fields = "question answer evidence is_root_cause"
	case "actions-create":
		fields = "title description assignee_id due_date status priority target_why_level"
		required = "title"
	case "actions-update":
		fields = "title description assignee_id due_date status priority completed_at"
	case "participants-create":
		fields = "user_id role"
		required = "user_id"
	}
	b := store.WikiObject{}
	for _, f := range strings.Fields(required) {
		if _, ok := raw[f]; !ok {
			writeFieldErrors(w, missingField("body", f))
			return nil, false
		}
	}
	if !fiveWhysDecodeFields(w, raw, b, op, fields, required) {
		return nil, false
	}
	if op == "whys-create" {
		if _, ok := b["is_root_cause"]; !ok {
			b["is_root_cause"] = false
		}
	}
	if op == "actions-create" {
		if _, ok := b["status"]; !ok {
			b["status"] = "pending"
		}
		if _, ok := b["priority"]; !ok {
			b["priority"] = "medium"
		}
	}
	if op == "participants-create" {
		if _, ok := b["role"]; !ok {
			b["role"] = "participant"
		}
	}
	return b, true
}

// fiveWhysRequest authenticates and dispatches analysis, nested resource and suggestion operations after validating path IDs.
func (s *Server) fiveWhysRequest(w http.ResponseWriter, r *http.Request, op string) {
	user, f := s.currentUser(r)
	if f != nil {
		writeDetail(w, f.status, f.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	id, child := "", ""
	for _, name := range []string{"project_id", "analysis_id", "step_id", "action_id", "participant_id"} {
		v := r.PathValue(name)
		if v == "" {
			continue
		}
		if !uuidPattern.MatchString(v) {
			writeFieldErrors(w, uuidField(pathLoc(name), v))
			return
		}
		if name == "project_id" || name == "analysis_id" {
			id = v
		} else {
			child = v
		}
	}
	b := store.WikiObject{}
	if op == "create" || op == "update" || strings.HasSuffix(op, "-create") || strings.HasSuffix(op, "-update") {
		var ok bool
		b, ok = fiveBody(w, r, op)
		if !ok {
			return
		}
	}
	if op == "list" {
		b["status_"] = r.URL.Query().Get("status_")
	}
	out, err := s.store.FiveWhys(r.Context(), principal(user), op, id, child, b)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if op == "suggest" {
		a := out.(store.WikiObject)
		chain := a["why_chain"].([]any)
		last := a["problem_statement"].(string)
		if len(chain) > 0 {
			step := chain[len(chain)-1].(map[string]any)
			if step["level"].(float64) >= 5 {
				writeJSON(w, 200, map[string]any{"suggestion": nil, "message": "已经到达5层分析，建议标记根因并制定纠正措施"})
				return
			}
			last = step["answer"].(string)
		}
		if utf8.RuneCountInString(last) > 50 {
			last = string([]rune(last)[:50])
		}
		suggestion := fmt.Sprintf("为什么%s？", last)
		if client, e := ai.NewClient(s.cfg.AI); e == nil {
			prompt := fmt.Sprintf("问题: %s\n", a["problem_statement"])
			for _, value := range chain {
				step := value.(map[string]any)
				prompt += fmt.Sprintf("第%v问: 为什么? 回答: %s\n", step["level"], step["answer"])
			}
			prompt += fmt.Sprintf("\n请建议第%d个'为什么'的问题，帮助找到根本原因。只返回问题本身。", len(chain)+1)
			if completion, e := client.ChatText(r.Context(), []ai.Message{{Role: "user", Content: prompt}}, 4096); e == nil {
				suggestion = completion.Content
			}
		}
		out = map[string]any{"suggestion": suggestion, "level": len(chain) + 1}
	}
	if op == "delete" || strings.HasSuffix(op, "-delete") {
		w.WriteHeader(204)
		return
	}
	status := 200
	if op == "create" || strings.HasSuffix(op, "-create") {
		status = 201
	}
	writeJSON(w, status, out)
}

// fiveWhysValidateSteps validates nested why steps in request order and normalizes levels and root-cause flags in place.
func fiveWhysValidateSteps(w http.ResponseWriter, f string, value any) bool {
	steps, ok := value.([]any)
	if !ok {
		writeFieldErrors(w, fieldError{Type: "list_type", Loc: bodyLoc(f), Msg: "Input should be a valid list"})
		return false
	}
	for i, v := range steps {
		step, ok := v.(map[string]any)
		if !ok {
			writeFieldErrors(w, fieldError{Type: "model_attributes_type", Loc: []any{"body", f, i}, Msg: "Input should be a valid dictionary"})
			return false
		}
		for _, name := range []string{"level", "question", "answer"} {
			if _, ok := step[name]; !ok {
				writeFieldErrors(w, fieldError{Type: "missing", Loc: []any{"body", f, i, name}, Msg: "Field required"})
				return false
			}
		}
		levelRaw, _ := json.Marshal(step["level"])
		level, ok := customFieldInt(levelRaw)
		if !ok || level < 1 || level > 10 {
			writeFieldErrors(w, fieldError{Type: "value_error", Loc: []any{"body", f, i, "level"}, Msg: "Level must be an integer between 1 and 10"})
			return false
		}
		step["level"] = level
		for _, name := range []string{"question", "answer"} {
			if _, ok := step[name].(string); !ok {
				writeFieldErrors(w, fieldError{Type: "string_type", Loc: []any{"body", f, i, name}, Msg: "Input should be a valid string"})
				return false
			}
		}
		if evidence, present := step["evidence"]; present && evidence != nil {
			if _, valid := evidence.(string); !valid {
				writeFieldErrors(w, fieldError{Type: "string_type", Loc: []any{"body", f, i, "evidence"}, Msg: "Input should be a valid string"})
				return false
			}
		}
		if root, present := step["is_root_cause"]; present {
			rootRaw, _ := json.Marshal(root)
			flag, valid := customFieldBool(rootRaw)
			if !valid {
				writeFieldErrors(w, fieldError{Type: "bool_parsing", Loc: []any{"body", f, i, "is_root_cause"}, Msg: "Input should be a valid boolean"})
				return false
			}
			step["is_root_cause"] = flag
		} else {
			step["is_root_cause"] = false
		}
	}
	return true
}

// fiveWhysDecodeFields applies operation-specific null rules before converting submitted values.
func fiveWhysDecodeFields(w http.ResponseWriter, raw map[string]json.RawMessage, b store.WikiObject, op, fields, required string) bool {
	for _, f := range strings.Fields(fields) {
		v, ok := raw[f]
		if !ok {
			continue
		}
		var value any
		if err := json.Unmarshal(v, &value); err != nil {
			return false
		}
		if value == nil {
			nonnull := required
			if op == "whys-create" {
				nonnull += " is_root_cause"
			}
			if op == "actions-create" {
				nonnull += " status priority"
			}
			if op == "participants-create" {
				nonnull += " role"
			}
			if strings.Contains(" "+nonnull+" ", " "+f+" ") {
				writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc(f), Msg: "Input should be a valid string"})
				return false
			}
			b[f] = nil
			continue
		}
		switch f {
		case "why_steps":
			if !fiveWhysValidateSteps(w, f, value) {
				return false
			}
		case "level", "target_why_level":
			n, ok := customFieldInt(v)
			value = n
			if !ok || (f == "level" && (n < 1 || n > 10)) {
				writeFieldErrors(w, fieldError{Type: "value_error", Loc: bodyLoc(f), Msg: "Input should be a valid integer in range"})
				return false
			}
		case "is_root_cause":
			flag, valid := customFieldBool(v)
			value = flag
			if !valid {
				writeFieldErrors(w, fieldError{Type: "bool_parsing", Loc: bodyLoc(f), Msg: "Input should be a valid boolean"})
				return false
			}
		default:
			text, ok := value.(string)
			if !ok {
				writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc(f), Msg: "Input should be a valid string"})
				return false
			}
			if strings.HasSuffix(f, "_id") && !uuidPattern.MatchString(text) {
				writeFieldErrors(w, uuidField(bodyLoc(f), text))
				return false
			}
		}
		b[f] = value
	}
	return true
}
