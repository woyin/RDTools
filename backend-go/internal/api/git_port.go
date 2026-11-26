package api

import (
	"encoding/json"
	"errors"
	"net/http"
	"net/url"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterGitPortRoutes registers /api/v1/repos metadata operations and read-only commits, tree and blob routes.
func (s *Server) RegisterGitPortRoutes(mux *http.ServeMux) {
	const base = "/api/v1/repos"
	mux.HandleFunc("GET "+base+"/{$}", s.gitPortCollection)
	mux.HandleFunc("POST "+base+"/{$}", s.gitPortCollection)
	for _, method := range []string{"GET", "PUT", "DELETE"} {
		mux.HandleFunc(method+" "+base+"/{repo_id}", s.gitPortRepository)
	}
	for _, action := range []string{"commits", "tree", "blob"} {
		mux.HandleFunc("GET "+base+"/{repo_id}/"+action, s.gitPortBrowse)
	}
}

func gitPortURL(target string) bool {
	parsed, err := url.Parse(target)
	return err == nil && parsed.Scheme == "https" && parsed.Hostname() != "" && parsed.User == nil
}

func decodeGitRepository(w http.ResponseWriter, r *http.Request) (map[string]any, bool) {
	var fields map[string]json.RawMessage
	if err := json.NewDecoder(r.Body).Decode(&fields); err != nil || fields == nil {
		writeFieldErrors(w, fieldError{Type: "model_attributes_type", Loc: []any{"body"}, Msg: "Input should be a valid dictionary or object to extract fields from"})
		return nil, false
	}
	data := make(map[string]any)
	keys := []string{"name", "url", "description", "default_branch"}
	if r.Method == http.MethodPost {
		keys = append(keys, "project_id")
	}
	for _, key := range keys {
		raw, ok := fields[key]
		required := r.Method == http.MethodPost && (key == "name" || key == "url" || key == "project_id")
		if !ok {
			if required {
				writeFieldErrors(w, missingField("body", key))
				return nil, false
			}
			continue
		}
		var value *string
		err := json.Unmarshal(raw, &value)
		if err != nil || (value == nil && (required || (r.Method == http.MethodPost && key == "default_branch"))) {
			writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc(key), Msg: "Input should be a valid string"})
			return nil, false
		}
		data[key] = value
	}
	return data, true
}

func (s *Server) gitPortCollection(w http.ResponseWriter, r *http.Request) {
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
		if err := s.store.GitRepositoryPermission(ctx, principal(user), project, authz.ActionView); err != nil {
			s.projectCRUDError(w, err)
			return
		}
		result, err := s.store.ListGitRepositories(ctx, project)
		if err != nil {
			s.projectCRUDError(w, err)
			return
		}
		writeJSON(w, 200, result)
		return
	}
	data, ok := decodeGitRepository(w, r)
	if !ok {
		return
	}
	projectRaw := *data["project_id"].(*string)
	project, ok := projectCRUDUUID(projectRaw)
	if !ok {
		writeFieldErrors(w, uuidField(bodyLoc("project_id"), projectRaw))
		return
	}
	if err := s.store.GitRepositoryPermission(ctx, principal(user), project, authz.ActionCreate); err != nil {
		s.projectCRUDError(w, err)
		return
	}
	if !validateGitRepositoryURL(w, data) {
		return
	}
	result, err := s.store.SaveGitRepository(ctx, "", project, data)
	if err != nil {
		s.gitPortError(w, err)
		return
	}
	writeJSON(w, 201, result)
}

// gitPortRepository resolves the repository ID and dispatches reads and mutations using the authenticated caller.
func (s *Server) gitPortRepository(w http.ResponseWriter, r *http.Request) {
	user, ok := s.projectCRUDUser(w, r)
	if !ok {
		return
	}
	id, ok := projectCRUDPath(w, r, "repo_id")
	if !ok {
		return
	}
	var data map[string]any
	if r.Method == http.MethodPut {
		data, ok = decodeGitRepository(w, r)
		if !ok {
			return
		}
	}
	ctx := r.Context()
	repository, err := s.store.GetGitRepository(ctx, id)
	if err != nil {
		s.gitPortError(w, err)
		return
	}
	actions := []string{authz.ActionView, authz.ActionDelete, authz.ActionEdit}
	switch r.Method {
	case http.MethodPut:
		actions = []string{authz.ActionEdit}
	case http.MethodDelete:
		actions = []string{authz.ActionDelete}
	}
	for _, action := range actions {
		if err := s.store.GitRepositoryPermission(ctx, principal(user), repository.Project, action); err != nil {
			s.projectCRUDError(w, err)
			return
		}
	}
	switch r.Method {
	case http.MethodGet:
		writeJSON(w, 200, repository.Body)
	case http.MethodPut:
		if !validateGitRepositoryURL(w, data) {
			return
		}
		result, err := s.store.SaveGitRepository(ctx, id, "", data)
		if err != nil {
			s.gitPortError(w, err)
			return
		}
		writeJSON(w, 200, result)
	case http.MethodDelete:
		if err := s.store.DeleteGitRepository(ctx, id); err != nil {
			s.gitPortError(w, err)
			return
		}
		w.WriteHeader(204)
	}
}

func validateGitRepositoryURL(w http.ResponseWriter, data map[string]any) bool {
	if target, has := data["url"]; has {
		value := target.(*string)
		if value == nil || !gitPortURL(*value) {
			writeDetail(w, 400, "仓库 URL 必须使用不含凭据的 HTTPS 地址", nil)
			return false
		}
	}
	return true
}

func (s *Server) gitPortError(w http.ResponseWriter, err error) {
	if errors.Is(err, store.ErrNotFound) {
		writeDetail(w, 404, "仓库不存在", nil)
		return
	}
	s.projectCRUDError(w, err)
}
