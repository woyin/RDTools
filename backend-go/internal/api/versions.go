package api

import (
	"encoding/json"
	"net/http"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterVersionRoutes registers project version and work-item version link endpoints.
func (s *Server) RegisterVersionRoutes(mux *http.ServeMux) {
	mux.HandleFunc("/api/v1/versions/", func(w http.ResponseWriter, r *http.Request) {
		parts := strings.Split(strings.TrimPrefix(r.URL.Path, "/api/v1/versions/"), "/")
		op := ""
		if len(parts) >= 2 && parts[0] == "projects" {
			r.SetPathValue("projectID", parts[1])
			if len(parts) == 2 {
				op = map[string]string{"GET": "list", "POST": "create"}[r.Method]
			} else if len(parts) == 3 && parts[2] == "report" && r.Method == "GET" {
				op = "report"
			}
		} else if len(parts) >= 2 && parts[0] == "work-items" {
			r.SetPathValue("workItemID", parts[1])
			if len(parts) == 2 {
				op = map[string]string{"GET": "links", "POST": "link"}[r.Method]
			} else if len(parts) == 3 && r.Method == "DELETE" {
				r.SetPathValue("linkID", parts[2])
				op = "unlink"
			}
		} else if len(parts) == 1 && parts[0] != "" {
			r.SetPathValue("versionID", parts[0])
			op = map[string]string{"GET": "get", "PUT": "update", "DELETE": "delete"}[r.Method]
		} else if len(parts) == 2 && parts[1] == "release" && r.Method == "POST" {
			r.SetPathValue("versionID", parts[0])
			op = "release"
		}
		if op == "" {
			http.NotFound(w, r)
			return
		}
		s.versionEndpoint(w, r, op)
	})
}

// versionEndpoint authenticates the caller, validates request data, and checks project permissions or delegates work-item link access checks.
func (s *Server) versionEndpoint(w http.ResponseWriter, r *http.Request, op string) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	for _, key := range []string{"projectID", "versionID", "workItemID", "linkID"} {
		if v := r.PathValue(key); v != "" && !uuidPattern.MatchString(v) {
			writeFieldErrors(w, uuidField(pathLoc(key), v))
			return
		}
	}
	data, ok := versionBody(w, r)
	if !ok {
		return
	}
	project := r.PathValue("projectID")
	id := r.PathValue("versionID")
	if op == "links" || op == "link" || op == "unlink" {
		s.versionWorkItemLinks(w, r, op, data)
		return
	}
	if id != "" {
		v, err := s.store.VersionByID(r.Context(), id)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		project = v["project_id"].(string)
	}
	write := op == "create" || op == "update" || op == "release" || op == "delete"
	if write {
		role, err := authz.ProjectRole(r.Context(), s.poolQuerier(), principal(user), &project)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		if role != authz.RoleOwner && role != authz.RoleAdmin {
			writeDetail(w, 403, "需要管理员权限", nil)
			return
		}
	} else {
		if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), &project, authz.ResourceProjects, authz.ActionView); err != nil {
			s.writeWorkItemError(w, err)
			return
		}
	}
	s.versionResource(w, r, user, op, id, project, data)
}

func (s *Server) versionWorkItemLinks(w http.ResponseWriter, r *http.Request, op string, data map[string]any) {
	action := "view"
	if op != "links" {
		action = "edit"
	}
	item, _, ok := s.loadWorkItem(w, r, r.PathValue("workItemID"), action)
	if !ok {
		return
	}
	switch op {
	case "links":
		v, err := s.store.WorkItemVersions(r.Context(), item.ID)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		writeJSON(w, 200, v)
	case "link":
		version, ok := data["version_id"].(string)
		if !ok || !uuidPattern.MatchString(version) {
			writeFieldErrors(w, uuidField(bodyLoc("version_id"), version))
			return
		}
		kind, ok := data["version_type"].(string)
		if !ok {
			writeFieldErrors(w, missingField("body", "version_type"))
			return
		}
		if kind != "affects" && kind != "fix" {
			writeDetail(w, 400, "version_type 必须是 'affects' 或 'fix'", nil)
			return
		}
		v, err := s.store.LinkVersion(r.Context(), item.ID, version, kind)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		writeJSON(w, 201, v)
	case "unlink":
		if err := s.store.UnlinkVersion(r.Context(), item.ID, r.PathValue("linkID")); err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		w.WriteHeader(204)
	}
}

func (s *Server) versionResource(w http.ResponseWriter, r *http.Request, user store.User, op, id, project string, data map[string]any) {
	var result any
	var err error
	status := 200
	switch op {
	case "list":
		result, err = s.store.ListVersions(r.Context(), project, r.URL.Query().Get("status_filter"))
	case "report":
		result, err = s.store.VersionReport(r.Context(), project)
	case "get":
		result, err = s.store.VersionByID(r.Context(), id)
	case "create":
		if _, ok := data["name"].(string); !ok {
			writeFieldErrors(w, missingField("body", "name"))
			return
		}
		result, err = s.store.CreateVersion(r.Context(), project, data)
		status = 201
	case "update":
		result, err = s.store.UpdateVersion(r.Context(), id, data)
	case "release":
		closeItems := false
		if value, ok := data["auto_close_work_items"]; ok {
			var valid bool
			closeItems, valid = value.(bool)
			if !valid {
				writeJSON(w, 422, errorBody{Detail: []any{}})
				return
			}
		}
		result, err = s.store.ReleaseVersion(r.Context(), id, user.ID, closeItems)
	case "delete":
		err = s.store.DeleteVersion(r.Context(), id)
		status = 204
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

func versionBody(w http.ResponseWriter, r *http.Request) (map[string]any, bool) {
	data := map[string]any{}
	if r.Method == "POST" || r.Method == "PUT" {
		if err := json.Unmarshal(readBody(r), &data); err != nil || data == nil {
			writeJSON(w, 422, errorBody{Detail: []any{}})
			return nil, false
		}
		for _, key := range []string{"name", "description", "release_date", "status", "version_id", "version_type"} {
			if value, ok := data[key]; ok && value != nil {
				if _, ok = value.(string); !ok {
					writeJSON(w, 422, errorBody{Detail: []any{}})
					return nil, false
				}
			}
		}
		if value, ok := data["release_date"].(string); ok {
			if _, err := time.Parse("2006-01-02", value); err != nil {
				writeJSON(w, 422, errorBody{Detail: []any{}})
				return nil, false
			}
		}
	}
	return data, true
}
