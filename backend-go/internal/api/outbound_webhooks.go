package api

import (
	"encoding/json"
	"errors"
	"net/http"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/outboundhttp"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterOutboundWebhooksRoutes registers /api/v1/outbound-webhooks routes for webhook configuration and management.
func (s *Server) RegisterOutboundWebhooksRoutes(mux *http.ServeMux) {
	const base = "/api/v1/outbound-webhooks"
	mux.HandleFunc("GET "+base+"/{$}", s.outboundWebhookCollection)
	mux.HandleFunc("POST "+base+"/{$}", s.outboundWebhookCollection)
	mux.HandleFunc("PUT "+base+"/{webhook_id}", s.outboundWebhookResource)
	mux.HandleFunc("DELETE "+base+"/{webhook_id}", s.outboundWebhookResource)
	mux.HandleFunc("GET "+base+"/{webhook_id}/logs", s.outboundWebhookResource)
	mux.HandleFunc("POST "+base+"/test", s.outboundWebhookTest)
}

// decodeOutboundWebhook validates webhook configuration, including destination and event filters, before persistence.
func decodeOutboundWebhook(w http.ResponseWriter, r *http.Request, test bool) (map[string]any, bool) {
	var body map[string]json.RawMessage
	if err := json.NewDecoder(r.Body).Decode(&body); err != nil || body == nil {
		writeFieldErrors(w, fieldError{Type: "model_attributes_type", Loc: []any{"body"}, Msg: "Input should be a valid dictionary or object to extract fields from"})
		return nil, false
	}
	fields := make(map[string]any)
	var required []string
	if test {
		required = []string{"url", "payload"}
	} else if r.Method == http.MethodPost {
		required = []string{"project_id", "name", "url"}
	}
	for _, name := range required {
		if _, ok := body[name]; !ok {
			writeFieldErrors(w, missingField("body", name))
			return nil, false
		}
	}
	allowed := map[string]any{"url": new(string), "secret": new(string), "headers": new(map[string]string)}
	if test {
		allowed["payload"] = new(map[string]any)
	} else {
		allowed["name"] = new(string)
		allowed["events"] = new([]string)
		allowed["enabled"] = new(bool)
		if r.Method == http.MethodPost {
			allowed["project_id"] = new(string)
		}
	}
	for name, target := range allowed {
		raw, exists := body[name]
		if !exists {
			continue
		}
		if !test && (name == "events" || name == "headers") && raw[0] == '"' {
			var text string
			_ = json.Unmarshal(raw, &text)
			raw = json.RawMessage(text)
		}
		err := json.Unmarshal(raw, target)
		if err != nil || (string(raw) == "null" && r.Method == http.MethodPost && (name == "url" || name == "name" || name == "project_id" || name == "enabled" || name == "payload")) {
			var input any
			_ = json.Unmarshal(body[name], &input)
			writeFieldErrors(w, fieldError{Type: "value_error", Loc: bodyLoc(name), Msg: "Input has an invalid type or value", Input: input})
			return nil, false
		}
		if string(raw) == "null" {
			fields[name] = nil
		} else {
			fields[name] = target
		}
	}
	return fields, true
}

func (s *Server) outboundWebhookCollection(w http.ResponseWriter, r *http.Request) {
	user, ok := s.projectCRUDUser(w, r)
	if !ok {
		return
	}
	ctx := r.Context()
	if r.Method == http.MethodGet {
		raw := r.URL.Query().Get("project_id")
		if !r.URL.Query().Has("project_id") {
			writeDetail(w, 400, "project_id 必填", nil)
			return
		}
		project, ok := projectCRUDUUID(raw)
		if !ok {
			writeFieldErrors(w, uuidField(queryLoc("project_id"), raw))
			return
		}
		if err := s.store.OutboundWebhookPermission(ctx, principal(user), project, authz.ActionView); err != nil {
			s.projectCRUDError(w, err)
			return
		}
		result, err := s.store.ListOutboundWebhooks(ctx, project)
		if err != nil {
			s.projectCRUDError(w, err)
			return
		}
		writeJSON(w, 200, result)
		return
	}
	data, ok := decodeOutboundWebhook(w, r, false)
	if !ok {
		return
	}
	raw := *data["project_id"].(*string)
	project, ok := projectCRUDUUID(raw)
	if !ok {
		writeFieldErrors(w, uuidField(bodyLoc("project_id"), raw))
		return
	}
	if err := s.store.OutboundWebhookPermission(ctx, principal(user), project, authz.ActionCreate); err != nil {
		s.projectCRUDError(w, err)
		return
	}
	if !validateOutboundWebhookTarget(w, r, data) {
		return
	}
	result, err := s.store.SaveOutboundWebhook(ctx, project, "", data)
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	writeJSON(w, 201, result)
}

func validateOutboundWebhookTarget(w http.ResponseWriter, r *http.Request, fields map[string]any) bool {
	target, ok := fields["url"].(*string)
	if !ok {
		return true
	}
	client, err := outboundhttp.Client(r.Context(), *target)
	if err != nil {
		writeDetail(w, 400, err.Error(), nil)
		return false
	}
	client.CloseIdleConnections()
	return true
}

// outboundWebhookResource validates the webhook ID before applying the operation in the caller’s project scope.
func (s *Server) outboundWebhookResource(w http.ResponseWriter, r *http.Request) {
	user, ok := s.projectCRUDUser(w, r)
	if !ok {
		return
	}
	id, ok := projectCRUDPath(w, r, "webhook_id")
	if !ok {
		return
	}
	action := authz.ActionView
	var data map[string]any
	var limit, offset int
	switch r.Method {
	case http.MethodPut:
		action = authz.ActionEdit
		data, ok = decodeOutboundWebhook(w, r, false)
		if !ok {
			return
		}
	case http.MethodDelete:
		action = authz.ActionDelete
	case http.MethodGet:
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
	ctx := r.Context()
	err := s.store.OutboundWebhookAccess(ctx, principal(user), id, action)
	if err != nil {
		s.outboundWebhookError(w, err)
		return
	}
	var result any
	switch r.Method {
	case http.MethodGet:
		result, err = s.store.OutboundWebhookLogs(ctx, id, limit, offset)
	case http.MethodDelete:
		err = s.store.DeleteOutboundWebhook(ctx, id)
	case http.MethodPut:
		if !validateOutboundWebhookTarget(w, r, data) {
			return
		}
		result, err = s.store.SaveOutboundWebhook(ctx, "", id, data)
	}
	if err != nil {
		s.outboundWebhookError(w, err)
		return
	}
	if r.Method == http.MethodDelete {
		w.WriteHeader(204)
		return
	}
	writeJSON(w, 200, result)
}

func (s *Server) outboundWebhookError(w http.ResponseWriter, err error) {
	if errors.Is(err, store.ErrNotFound) {
		writeDetail(w, 404, "Webhook 不存在", nil)
		return
	}
	s.projectCRUDError(w, err)
}

func (s *Server) outboundWebhookTest(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.projectCRUDUser(w, r); !ok {
		return
	}
	data, ok := decodeOutboundWebhook(w, r, true)
	if !ok {
		return
	}
	target := *data["url"].(*string)
	client, err := outboundhttp.Client(r.Context(), target)
	if err != nil {
		writeDetail(w, 400, err.Error(), nil)
		return
	}
	defer client.CloseIdleConnections()
	client.Timeout = 15 * time.Second
	secret := ""
	if value, ok := data["secret"].(*string); ok {
		secret = *value
	}
	var headers map[string]string
	if value, ok := data["headers"].(*map[string]string); ok {
		headers = *value
	}
	payload, err := json.Marshal(data["payload"])
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	writeJSON(w, 200, store.TryOutboundWebhook(r.Context(), client, target, secret, headers, payload, 2000))
}
