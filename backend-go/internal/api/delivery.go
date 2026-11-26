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

// RegisterDeliveryRoutes registers /api/v1/delivery/publications routes for publication intents and their checks.
func (s *Server) RegisterDeliveryRoutes(mux *http.ServeMux) {
	const base = "/api/v1/delivery/publications"
	mux.HandleFunc("GET "+base+"/{$}", s.deliveryPublicationCollection)
	mux.HandleFunc("POST "+base+"/{$}", s.deliveryPublicationCollection)
	mux.HandleFunc("GET "+base+"/{intent_id}", s.deliveryPublication)
	mux.HandleFunc("GET "+base+"/{intent_id}/checks", s.deliveryChecks)
	mux.HandleFunc("POST "+base+"/{intent_id}/checks/reconcile", s.deliveryChecks)
}

// deliveryPublicationCollection lists publication intents or validates and submits a new intent using the authenticated actor.
func (s *Server) deliveryPublicationCollection(w http.ResponseWriter, r *http.Request) {
	user, ok := s.projectCRUDUser(w, r)
	if !ok {
		return
	}
	ctx := r.Context()
	if r.Method == http.MethodPost {
		var input store.DeliveryPublicationInput
		var fields map[string]json.RawMessage
		if err := json.NewDecoder(r.Body).Decode(&fields); err != nil || fields == nil {
			writeFieldErrors(w, fieldError{Type: "model_attributes_type", Loc: []any{"body"}, Msg: "Input should be a valid dictionary or object to extract fields from"})
			return
		}
		for _, field := range []struct {
			name    string
			dest    *string
			maximum int
		}{
			{"operation_id", &input.Operation, 100}, {"project_id", &input.Project, 0}, {"repository_id", &input.Repository, 0}, {"artifact_id", &input.Artifact, 0}, {"approval_id", &input.Approval, 0}, {"target_branch", &input.Branch, 255},
		} {
			raw, has := fields[field.name]
			if !has {
				writeFieldErrors(w, missingField("body", field.name))
				return
			}
			if json.Unmarshal(raw, field.dest) != nil || string(raw) == "null" {
				writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc(field.name), Msg: "Input should be a valid string"})
				return
			}
			if field.maximum == 0 {
				id, ok := projectCRUDUUID(*field.dest)
				if !ok {
					writeFieldErrors(w, uuidField(bodyLoc(field.name), *field.dest))
					return
				}
				*field.dest = id
			} else {
				*field.dest = strings.TrimSpace(*field.dest)
				if length := utf8.RuneCountInString(*field.dest); length < 1 || length > field.maximum {
					writeFieldErrors(w, fieldError{Type: "value_error", Loc: bodyLoc(field.name), Msg: "Input should satisfy the string length constraint", Input: *field.dest})
					return
				}
			}
		}
		if !deliveryValidBranch(input.Branch) {
			writeFieldErrors(w, fieldError{Type: "value_error", Loc: bodyLoc("target_branch"), Msg: "Value error, target_branch 不是有效的 Git 分支名", Input: input.Branch})
			return
		}
		result, err := s.store.CreateDeliveryPublication(ctx, principal(user), input)
		if err != nil {
			s.deliveryError(w, err)
			return
		}
		writeJSON(w, 201, result)
		return
	}
	q := r.URL.Query()
	if !q.Has("project_id") {
		writeFieldErrors(w, missingField("query", "project_id"))
		return
	}
	project, ok := projectCRUDUUID(q.Get("project_id"))
	if !ok {
		writeFieldErrors(w, uuidField(queryLoc("project_id"), q.Get("project_id")))
		return
	}
	var status *string
	if q.Has("status") {
		value := q.Get("status")
		values := []string{"pending", "succeeded", "unknown", "failed"}
		if !slices.Contains(values, value) {
			writeFieldErrors(w, enumField(queryLoc("status"), value, values))
			return
		}
		status = &value
	}
	limit, problem := readQueryInt(r, "limit", 100, 1, 200)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	result, err := s.store.ListDeliveryPublications(ctx, principal(user), project, status, limit)
	if err != nil {
		s.deliveryError(w, err)
		return
	}
	writeJSON(w, 200, result)
}

// deliveryValidBranch checks that a proposed publication branch conforms to Git branch naming rules.
func deliveryValidBranch(value string) bool {
	if strings.HasPrefix(value, "/") || strings.HasPrefix(value, "-") || strings.HasSuffix(value, "/") || value == "@" || strings.Contains(value, "//") || strings.Contains(value, "..") || strings.Contains(value, "@{") || strings.ContainsAny(value, " ~^:?*[\\") {
		return false
	}
	for _, c := range value {
		if c < 32 || c == 127 {
			return false
		}
	}
	for _, segment := range strings.Split(value, "/") {
		if strings.HasPrefix(segment, ".") || strings.HasSuffix(segment, ".") || strings.HasSuffix(strings.ToLower(segment), ".lock") {
			return false
		}
	}
	return true
}

func (s *Server) deliveryPublication(w http.ResponseWriter, r *http.Request) {
	user, ok := s.projectCRUDUser(w, r)
	if !ok {
		return
	}
	id, ok := projectCRUDPath(w, r, "intent_id")
	if !ok {
		return
	}
	result, _, err := s.store.GetDeliveryPublication(r.Context(), principal(user), id)
	if err != nil {
		s.deliveryError(w, err)
		return
	}
	writeJSON(w, 200, result)
}

func (s *Server) deliveryError(w http.ResponseWriter, err error) {
	if errors.Is(err, store.ErrNotFound) {
		writeDetail(w, 404, "发布意图不存在", nil)
		return
	}
	s.projectCRUDError(w, err)
}

func (s *Server) deliveryChecks(w http.ResponseWriter, r *http.Request) {
	user, ok := s.projectCRUDUser(w, r)
	if !ok {
		return
	}
	id, ok := projectCRUDPath(w, r, "intent_id")
	if !ok {
		return
	}
	ctx := r.Context()
	_, project, err := s.store.GetDeliveryPublication(ctx, principal(user), id)
	if err != nil {
		s.deliveryError(w, err)
		return
	}
	if r.Method == http.MethodPost {
		if err := s.store.IntegrationPermission(ctx, principal(user), project, authz.ActionAdminister); err != nil {
			s.deliveryError(w, err)
			return
		}
		if err := s.store.ReconcileDeliveryChecks(ctx, id); err != nil {
			s.deliveryError(w, err)
			return
		}
	}
	result, err := s.store.SummarizeDeliveryChecks(ctx, id)
	if err != nil {
		s.deliveryError(w, err)
		return
	}
	writeJSON(w, 200, result)
}
