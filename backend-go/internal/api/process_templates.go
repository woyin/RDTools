package api

import (
	"encoding/json"
	"errors"
	"net/http"
	"slices"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterProcessTemplatesRoutes registers enterprise process template
// collection and detail endpoints.
func (s *Server) RegisterProcessTemplatesRoutes(mux *http.ServeMux) {
	const base = "/api/v1/process-templates"
	mux.HandleFunc("GET "+base, s.listProcessTemplates)
	mux.HandleFunc("GET "+base+"/{$}", s.listProcessTemplates)
	mux.HandleFunc("POST "+base, s.createProcessTemplate)
	mux.HandleFunc("POST "+base+"/{$}", s.createProcessTemplate)
	mux.HandleFunc("GET "+base+"/{template_id}", s.getProcessTemplate)
	mux.HandleFunc("PUT "+base+"/{template_id}", s.updateProcessTemplate)
	mux.HandleFunc("DELETE "+base+"/{template_id}", s.deleteProcessTemplate)
}

func (s *Server) listProcessTemplates(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireUser(w, r); !ok {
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
	result, err := s.store.ListProcessTemplates(r.Context(), active)
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	writeJSON(w, 200, result)
}

// processTemplateBody validates a create or partial update payload. A nil
// pointer field means the caller did not supply it.
func processTemplateBody(w http.ResponseWriter, r *http.Request, create bool) (store.ProcessTemplateInput, bool) {
	raw, ok := projectCRUDObject(w, r)
	if !ok {
		return store.ProcessTemplateInput{}, false
	}
	var input store.ProcessTemplateInput
	for _, parse := range []func(map[string]json.RawMessage, *store.ProcessTemplateInput) bool{
		func(raw map[string]json.RawMessage, input *store.ProcessTemplateInput) bool {
			return processTemplateName(w, raw, create, input)
		},
		func(raw map[string]json.RawMessage, input *store.ProcessTemplateInput) bool {
			return processTemplateDescription(w, raw, input)
		},
		func(raw map[string]json.RawMessage, input *store.ProcessTemplateInput) bool {
			return processTemplateMethodology(w, raw, create, input)
		},
		func(raw map[string]json.RawMessage, input *store.ProcessTemplateInput) bool {
			return processTemplatePortfolio(w, raw, input)
		},
		func(raw map[string]json.RawMessage, input *store.ProcessTemplateInput) bool {
			return processTemplateStageField(w, raw, input)
		},
		func(raw map[string]json.RawMessage, input *store.ProcessTemplateInput) bool {
			return processTemplateGateConfig(w, raw, input)
		},
		func(raw map[string]json.RawMessage, input *store.ProcessTemplateInput) bool {
			return processTemplateActive(w, raw, create, input)
		},
	} {
		if !parse(raw, &input) {
			return store.ProcessTemplateInput{}, false
		}
	}
	return input, true
}

func processTemplateName(w http.ResponseWriter, raw map[string]json.RawMessage, create bool, input *store.ProcessTemplateInput) bool {
	value, exists := raw["name"]
	if !exists {
		if create {
			writeFieldErrors(w, missingField("body", "name"))
			return false
		}
		return true
	}
	var name string
	if isNull(value) || json.Unmarshal(value, &name) != nil {
		writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc("name"), Msg: "Input should be a valid string"})
		return false
	}
	if strings.TrimSpace(name) == "" {
		writeFieldErrors(w, invalidValue(bodyLoc("name"), nil, "name 不能为空"))
		return false
	}
	input.Name = &name
	return true
}

func processTemplateDescription(w http.ResponseWriter, raw map[string]json.RawMessage, input *store.ProcessTemplateInput) bool {
	value, exists := raw["description"]
	if !exists || isNull(value) {
		return true
	}
	var description string
	if json.Unmarshal(value, &description) != nil {
		writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc("description"), Msg: "Input should be a valid string"})
		return false
	}
	input.Description = &description
	return true
}

func processTemplateMethodology(w http.ResponseWriter, raw map[string]json.RawMessage, create bool, input *store.ProcessTemplateInput) bool {
	value, exists := raw["methodology"]
	if !exists {
		if create {
			writeFieldErrors(w, missingField("body", "methodology"))
			return false
		}
		return true
	}
	var methodology string
	if isNull(value) || json.Unmarshal(value, &methodology) != nil {
		writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc("methodology"), Msg: "Input should be a valid string"})
		return false
	}
	if !slices.Contains(processMethodologies, methodology) {
		writeFieldErrors(w, enumField(bodyLoc("methodology"), methodology, processMethodologies))
		return false
	}
	input.Methodology = &methodology
	return true
}

func processTemplatePortfolio(w http.ResponseWriter, raw map[string]json.RawMessage, input *store.ProcessTemplateInput) bool {
	value, exists := raw["portfolio_id"]
	if !exists {
		return true
	}
	input.PortfolioSet = true
	if isNull(value) {
		return true
	}
	var text string
	if json.Unmarshal(value, &text) != nil {
		writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc("portfolio_id"), Msg: "Input should be a valid string"})
		return false
	}
	id, ok := projectCRUDUUID(text)
	if !ok {
		writeFieldErrors(w, uuidField(bodyLoc("portfolio_id"), text))
		return false
	}
	input.PortfolioID = &id
	return true
}

func processTemplateStageField(w http.ResponseWriter, raw map[string]json.RawMessage, input *store.ProcessTemplateInput) bool {
	value, exists := raw["stages"]
	if !exists {
		return true
	}
	var entries []json.RawMessage
	if isNull(value) || json.Unmarshal(value, &entries) != nil {
		writeFieldErrors(w, fieldError{Type: "list_type", Loc: bodyLoc("stages"), Msg: "Input should be a valid list"})
		return false
	}
	stages := make([]map[string]any, 0, len(entries))
	for _, entry := range entries {
		var stage map[string]any
		if json.Unmarshal(entry, &stage) != nil || stage == nil || !processStageBody(stage, true) {
			writeFieldErrors(w, invalidValue(bodyLoc("stages"), nil, "stages 包含无效阶段"))
			return false
		}
		filtered := map[string]any{}
		for _, field := range processStageTemplateFields {
			if fieldValue, ok := stage[field]; ok {
				filtered[field] = fieldValue
			}
		}
		stages = append(stages, filtered)
	}
	input.Stages = &stages
	return true
}

func processTemplateGateConfig(w http.ResponseWriter, raw map[string]json.RawMessage, input *store.ProcessTemplateInput) bool {
	value, exists := raw["gate_config"]
	if !exists {
		return true
	}
	var gate map[string]any
	if isNull(value) || json.Unmarshal(value, &gate) != nil || gate == nil {
		writeFieldErrors(w, fieldError{Type: "dict_type", Loc: bodyLoc("gate_config"), Msg: "Input should be a valid dictionary"})
		return false
	}
	if message := validateGateConfig(gate); message != "" {
		writeFieldErrors(w, invalidValue(bodyLoc("gate_config"), nil, message))
		return false
	}
	input.GateConfig = &gate
	return true
}

func processTemplateActive(w http.ResponseWriter, raw map[string]json.RawMessage, create bool, input *store.ProcessTemplateInput) bool {
	value, exists := raw["is_active"]
	if !exists || create {
		return true
	}
	var active bool
	if isNull(value) || json.Unmarshal(value, &active) != nil {
		writeFieldErrors(w, fieldError{Type: "bool_type", Loc: bodyLoc("is_active"), Msg: "Input should be a valid boolean"})
		return false
	}
	input.IsActive = &active
	return true
}

// validateGateConfig rejects gate_config entries whose types would corrupt the
// stored policy. Unknown keys are rejected to keep the contract closed.
func validateGateConfig(gate map[string]any) string {
	for key, value := range gate {
		switch key {
		case "enabled_clauses":
			list, ok := value.([]any)
			if !ok {
				return "gate_config.enabled_clauses 必须是字符串数组"
			}
			for _, item := range list {
				if _, ok := item.(string); !ok {
					return "gate_config.enabled_clauses 必须是字符串数组"
				}
			}
		case "enforce_on_done", "require_spec_gate_on_start":
			if _, ok := value.(bool); !ok {
				return "gate_config." + key + " 必须是布尔值"
			}
		case "max_pending_reviews_warn", "max_pending_reviews_crit":
			if number, ok := value.(float64); !ok || number != float64(int(number)) {
				return "gate_config." + key + " 必须是整数"
			}
		case "rework_rate_warn_pct", "rework_rate_crit_pct":
			if _, ok := value.(float64); !ok {
				return "gate_config." + key + " 必须是数值"
			}
		default:
			return "gate_config 包含未知字段: " + key
		}
	}
	return ""
}

func (s *Server) createProcessTemplate(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireAdmin(w, r)
	if !ok {
		return
	}
	input, ok := processTemplateBody(w, r, true)
	if !ok {
		return
	}
	result, err := s.store.CreateProcessTemplate(r.Context(), input, user.ID)
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	writeJSON(w, 201, result)
}

func (s *Server) processTemplateID(w http.ResponseWriter, r *http.Request) (string, bool) {
	return projectCRUDPath(w, r, "template_id")
}

func (s *Server) getProcessTemplate(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireUser(w, r); !ok {
		return
	}
	id, ok := s.processTemplateID(w, r)
	if !ok {
		return
	}
	result, err := s.store.GetProcessTemplate(r.Context(), id)
	if errors.Is(err, store.ErrNotFound) {
		writeDetail(w, 404, "流程模板不存在", nil)
		return
	}
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	writeJSON(w, 200, result)
}

func (s *Server) updateProcessTemplate(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireAdmin(w, r); !ok {
		return
	}
	id, ok := s.processTemplateID(w, r)
	if !ok {
		return
	}
	input, ok := processTemplateBody(w, r, false)
	if !ok {
		return
	}
	result, err := s.store.UpdateProcessTemplate(r.Context(), id, input)
	if errors.Is(err, store.ErrNotFound) {
		writeDetail(w, 404, "流程模板不存在", nil)
		return
	}
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	writeJSON(w, 200, result)
}

func (s *Server) deleteProcessTemplate(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireAdmin(w, r); !ok {
		return
	}
	id, ok := s.processTemplateID(w, r)
	if !ok {
		return
	}
	err := s.store.DeleteProcessTemplate(r.Context(), id)
	if errors.Is(err, store.ErrNotFound) {
		writeDetail(w, 404, "流程模板不存在", nil)
		return
	}
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	w.WriteHeader(204)
}
