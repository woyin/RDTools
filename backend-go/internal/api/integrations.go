package api

import (
	"encoding/json"
	"errors"
	"net/http"
	"slices"
	"strings"
	"unicode/utf8"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

var integrationPlatforms = []string{"github", "gitlab", "jenkins", "github_actions", "feishu", "dingtalk", "slack", "generic_webhook"}

// RegisterIntegrationsRoutes registers /api/v1/integrations routes for configuration, connection tests and inbound webhooks.
func (s *Server) RegisterIntegrationsRoutes(mux *http.ServeMux) {
	const base = "/api/v1/integrations"
	mux.HandleFunc("GET "+base+"/{$}", s.integrationCollection)
	mux.HandleFunc("POST "+base+"/{$}", s.integrationCollection)
	for _, method := range []string{"GET", "PUT", "DELETE"} {
		mux.HandleFunc(method+" "+base+"/{integration_id}", s.integrationResource)
	}
	mux.HandleFunc("GET "+base+"/{integration_id}/events", s.integrationResource)
	mux.HandleFunc("POST "+base+"/{integration_id}/sync", s.integrationResource)
	mux.HandleFunc("POST "+base+"/webhooks/{integration_id}/{token}", s.integrationWebhook)
	mux.HandleFunc("POST "+base+"/test-connection", s.integrationTestConnection)
}

type integrationInput struct {
	project, platform, name string
	config                  map[string]any
	update                  map[string]any
}

// decodeIntegrationInput validates create, update or test input and preserves explicit nulls allowed in updates.
func decodeIntegrationInput(w http.ResponseWriter, r *http.Request, mode string) (integrationInput, bool) {
	data := integrationInput{update: make(map[string]any)}
	var fields map[string]json.RawMessage
	if err := json.NewDecoder(r.Body).Decode(&fields); err != nil || fields == nil {
		writeFieldErrors(w, fieldError{Type: "model_attributes_type", Loc: []any{"body"}, Msg: "Input should be a valid dictionary or object to extract fields from"})
		return data, false
	}
	fieldsSpec := map[string]*string{"name": &data.name}
	if mode != "update" {
		fieldsSpec["project_id"] = &data.project
		fieldsSpec["integration_type"] = &data.platform
	}
	if mode == "test" {
		delete(fieldsSpec, "name")
	}
	for field, dest := range fieldsSpec {
		raw, ok := fields[field]
		if !ok {
			if mode != "update" {
				writeFieldErrors(w, missingField("body", field))
				return data, false
			}
			continue
		}
		if string(raw) == "null" && mode == "update" {
			data.update[field] = nil
			continue
		}
		if err := json.Unmarshal(raw, dest); err != nil || string(raw) == "null" {
			writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc(field), Msg: "Input should be a valid string"})
			return data, false
		}
		data.update[field] = *dest
	}
	if mode != "update" {
		project, ok := projectCRUDUUID(data.project)
		if !ok {
			writeFieldErrors(w, uuidField(bodyLoc("project_id"), data.project))
			return data, false
		}
		data.project = project
		if !slices.Contains(integrationPlatforms, data.platform) {
			writeFieldErrors(w, enumField(bodyLoc("integration_type"), data.platform, integrationPlatforms))
			return data, false
		}
	}
	if !integrationDecodeConfig(w, fields, mode, &data) {
		return data, false
	}
	if raw, ok := fields["enabled"]; ok && mode == "update" {
		if string(raw) == "null" {
			data.update["enabled"] = nil
		} else {
			var enabled bool
			if err := json.Unmarshal(raw, &enabled); err != nil {
				writeFieldErrors(w, fieldError{Type: "bool_parsing", Loc: bodyLoc("enabled"), Msg: "Input should be a valid boolean"})
				return data, false
			}
			data.update["enabled"] = enabled
		}
	}
	return data, true
}

func (s *Server) integrationCollection(w http.ResponseWriter, r *http.Request) {
	user, ok := s.projectCRUDUser(w, r)
	if !ok {
		return
	}
	ctx := r.Context()
	if r.Method == http.MethodGet {
		raw := r.URL.Query().Get("project_id")
		if !r.URL.Query().Has("project_id") {
			writeFieldErrors(w, missingField("query", "project_id"))
			return
		}
		project, ok := projectCRUDUUID(raw)
		if !ok {
			writeFieldErrors(w, uuidField(queryLoc("project_id"), raw))
			return
		}
		if err := s.store.IntegrationPermission(ctx, principal(user), project, authz.ActionView); err != nil {
			s.projectCRUDError(w, err)
			return
		}
		result, err := s.store.ListIntegrations(ctx, project)
		if err != nil {
			s.projectCRUDError(w, err)
			return
		}
		for i, raw := range result {
			result[i] = redactIntegrationResult(raw)
		}
		writeJSON(w, 200, result)
		return
	}
	data, ok := decodeIntegrationInput(w, r, "create")
	if !ok {
		return
	}
	if err := s.store.IntegrationPermission(ctx, principal(user), data.project, authz.ActionCreate); err != nil {
		s.projectCRUDError(w, err)
		return
	}
	result, err := s.store.CreateIntegration(ctx, data.project, data.platform, data.name, data.config)
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	writeJSON(w, 201, redactIntegrationResult(result))
}

// integrationResource validates the integration ID and dispatches reads, updates and deletion after checking project access.
func (s *Server) integrationResource(w http.ResponseWriter, r *http.Request) {
	user, ok := s.projectCRUDUser(w, r)
	if !ok {
		return
	}
	id, ok := projectCRUDPath(w, r, "integration_id")
	if !ok {
		return
	}
	ctx := r.Context()
	var input integrationInput
	if r.Method == http.MethodPut {
		input, ok = decodeIntegrationInput(w, r, "update")
		if !ok {
			return
		}
	}
	var limit, offset int
	events := strings.HasSuffix(r.URL.Path, "/events")
	if events {
		var problem *fieldError
		limit, problem = readQueryInt(r, "limit", 50, 1, 200)
		if problem == nil {
			offset, problem = readQueryInt(r, "offset", 0, 0, int(^uint(0)>>1))
		}
		if problem != nil {
			writeFieldErrors(w, *problem)
			return
		}
	}
	project, err := s.store.IntegrationProject(ctx, id)
	if err != nil {
		s.integrationError(w, err)
		return
	}
	actions := []string{authz.ActionView}
	switch r.Method {
	case http.MethodGet:
		if !events {
			actions = []string{authz.ActionEdit, authz.ActionDelete, authz.ActionView}
		}
	case http.MethodPost, http.MethodPut:
		actions = []string{authz.ActionEdit}
	case http.MethodDelete:
		actions = []string{authz.ActionDelete}
	}
	for _, action := range actions {
		if err := s.store.IntegrationPermission(ctx, principal(user), project, action); err != nil {
			s.projectCRUDError(w, err)
			return
		}
	}
	if events {
		rows, err := s.store.IntegrationEvents(ctx, id, limit, offset)
		if err != nil {
			s.integrationError(w, err)
			return
		}
		for i, raw := range rows {
			rows[i] = decodeIntegrationEvent(raw)
		}
		writeJSON(w, 200, rows)
		return
	}
	var result json.RawMessage
	switch r.Method {
	case http.MethodGet:
		result, err = s.store.GetIntegration(ctx, id)
	case http.MethodPut:
		result, err = s.store.UpdateIntegration(ctx, id, input.update)
	case http.MethodPost:
		result, err = s.store.SyncIntegration(ctx, id)
	case http.MethodDelete:
		err = s.store.DeleteIntegration(ctx, id)
	}
	if err != nil {
		s.integrationError(w, err)
		return
	}
	if r.Method == http.MethodDelete {
		w.WriteHeader(204)
		return
	}
	writeJSON(w, 200, redactIntegrationResult(result))
}

func (s *Server) integrationError(w http.ResponseWriter, err error) {
	if errors.Is(err, store.ErrNotFound) {
		writeDetail(w, 404, "集成不存在", nil)
		return
	}
	s.projectCRUDError(w, err)
}

func redactIntegrationResult(raw json.RawMessage) json.RawMessage {
	var row map[string]any
	if json.Unmarshal(raw, &row) != nil {
		return raw
	}
	redactIntegrationConfig(row["config"])
	data, _ := json.Marshal(row)
	return data
}

func redactIntegrationConfig(value any) {
	switch v := value.(type) {
	case map[string]any:
		for key, field := range v {
			switch strings.ToLower(key) {
			case "token", "secret", "webhook_secret", "password", "api_key", "client_secret", "private_key":
				if integrationTruthy(field) {
					v[key] = "***"
				}
			default:
				redactIntegrationConfig(field)
			}
		}
	case []any:
		for _, entry := range v {
			redactIntegrationConfig(entry)
		}
	}
}

func integrationTruthy(value any) bool {
	switch v := value.(type) {
	case nil:
		return false
	case string:
		return v != ""
	case bool:
		return v
	case float64:
		return v != 0
	case json.Number:
		return string(v) != "0" && string(v) != "0.0"
	case []any:
		return len(v) != 0
	case map[string]any:
		return len(v) != 0
	default:
		return true
	}
}

func decodeIntegrationEvent(raw json.RawMessage) json.RawMessage {
	var row map[string]json.RawMessage
	if json.Unmarshal(raw, &row) != nil {
		return raw
	}
	var text string
	if json.Unmarshal(row["payload"], &text) == nil && json.Valid([]byte(text)) {
		row["payload"] = json.RawMessage(text)
	}
	data, _ := json.Marshal(row)
	return data
}

// integrationDecodeConfig permits encoded dictionaries for persistence and requires an object for connection tests.
func integrationDecodeConfig(w http.ResponseWriter, fields map[string]json.RawMessage, mode string, data *integrationInput) bool {
	if raw, ok := fields["config"]; ok {
		if mode != "test" && raw[0] == '"' {
			var encoded string
			_ = json.Unmarshal(raw, &encoded)
			raw = json.RawMessage(encoded)
		}
		if err := json.Unmarshal(raw, &data.config); err != nil || (mode == "test" && data.config == nil) {
			writeFieldErrors(w, fieldError{Type: "dict_type", Loc: bodyLoc("config"), Msg: "Input should be a valid dictionary"})
			return false
		}
		if checks, has := data.config["required_checks"]; has && mode != "test" {
			names, ok := checks.([]any)
			if !ok || len(names) == 0 || len(names) > 100 {
				writeFieldErrors(w, fieldError{Type: "value_error", Loc: bodyLoc("config"), Msg: "Value error, required_checks must contain between 1 and 100 names"})
				return false
			}
			seen := make(map[string]bool)
			for i, n := range names {
				name, ok := n.(string)
				name = strings.TrimSpace(name)
				if !ok || name == "" || utf8.RuneCountInString(name) > 255 || seen[name] {
					writeFieldErrors(w, fieldError{Type: "value_error", Loc: bodyLoc("config"), Msg: "Value error, required_checks names must be unique non-empty strings up to 255 chars"})
					return false
				}
				seen[name] = true
				names[i] = name
			}
		}
		data.update["config"] = data.config
	} else if mode == "test" {
		writeFieldErrors(w, missingField("body", "config"))
		return false
	}
	return true
}
