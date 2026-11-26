package api

import (
	"net/http"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterTestCaseRoutes registers test-case collection, source lookup, and draft endpoints.
func (s *Server) RegisterTestCaseRoutes(mux *http.ServeMux) {
	mux.HandleFunc("/api/v1/test-cases/", s.testCaseEndpoint)
}

// testCaseEndpoint resolves the target project and checks testing permissions before dispatching test-case operations.
func (s *Server) testCaseEndpoint(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	parts := strings.Split(strings.TrimPrefix(r.URL.Path, "/api/v1/test-cases/"), "/")
	id := parts[0]
	if id == "drafts" {
		s.testCaseDraftEndpoint(w, r, user, parts)
		return
	}
	if len(parts) == 2 && (id == "by-work-item" || id == "by-requirement") && r.Method == "GET" {
		s.testCaseBySource(w, r, user, id, parts[1])
		return
	}
	if len(parts) != 1 {
		http.NotFound(w, r)
		return
	}
	if id != "" && !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("test_case_id"), id))
		return
	}
	data, ok := testCaseBody(w, r)
	if !ok {
		return
	}
	project := ""
	var existing map[string]any
	if id != "" {
		item, err := s.store.TestCaseByID(r.Context(), id)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		existing = item
		project = item["project_id"].(string)
	} else if r.Method == "POST" {
		project = data["project_id"].(string)
	} else {
		project = r.URL.Query().Get("project_id")
	}
	if project != "" {
		if !uuidPattern.MatchString(project) {
			writeFieldErrors(w, uuidField(queryLoc("project_id"), project))
			return
		}
		action := authz.ActionView
		if r.Method == "POST" {
			action = authz.ActionCreate
		} else if r.Method == "PUT" {
			action = authz.ActionEdit
		} else if r.Method == "DELETE" {
			action = authz.ActionDelete
		}
		if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), &project, authz.ResourceTesting, action); err != nil {
			s.writeWorkItemError(w, err)
			return
		}
	}
	s.testCaseResource(w, r, id, project, data, existing)
}

func (s *Server) testCaseBySource(w http.ResponseWriter, r *http.Request, user store.User, id, source string) {
	if !uuidPattern.MatchString(source) {
		writeFieldErrors(w, uuidField(pathLoc("work_item_id"), source))
		return
	}
	if id == "by-requirement" {
		var err error
		source, err = s.store.ResolveTestingRequirement(r.Context(), source)
		if err != nil {
			writeDetail(w, 404, "需求不存在", nil)
			return
		}
	}
	item, _, visible := s.loadWorkItem(w, r, source, "view")
	if !visible {
		return
	}
	if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), item.ProjectID, authz.ResourceTesting, authz.ActionView); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	result, err := s.store.ListTestCases(r.Context(), map[string]any{"work_item_id": source}, 0, 2147483647)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, result)
}

// testCaseResource handles test-case collection and detail operations after project authorization by the caller.
func (s *Server) testCaseResource(w http.ResponseWriter, r *http.Request, id, project string, data, existing map[string]any) {
	var result any
	var err error
	status := 200
	switch r.Method {
	case "GET":
		if id != "" {
			result = existing
		} else {
			skip, limit, valid := testingPage(w, r)
			if !valid {
				return
			}
			filters := map[string]any{}
			if project != "" {
				filters["project_id"] = project
			}
			if work := r.URL.Query().Get("work_item_id"); work != "" {
				if !uuidPattern.MatchString(work) {
					writeFieldErrors(w, uuidField(queryLoc("work_item_id"), work))
					return
				}
				filters["work_item_id"] = work
			}
			result, err = s.store.ListTestCases(r.Context(), filters, skip, limit)
		}
	case "POST":
		if id != "" {
			http.NotFound(w, r)
			return
		}
		for key, value := range map[string]any{"priority": "medium", "type": "functional", "status": "draft", "ai_generated": false, "covered_acceptance_item_ids": []string{}} {
			if _, present := data[key]; !present {
				data[key] = value
			}
		}
		result, err = s.store.SaveTestCase(r.Context(), "", data)
		status = 201
	case "PUT":
		if id == "" {
			http.NotFound(w, r)
			return
		}
		result, err = s.store.SaveTestCase(r.Context(), id, data)
	case "DELETE":
		if id == "" {
			http.NotFound(w, r)
			return
		}
		err = s.store.DeleteTestCase(r.Context(), id)
		status = 204
	default:
		http.NotFound(w, r)
		return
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

func testCaseBody(w http.ResponseWriter, r *http.Request) (map[string]any, bool) {
	data := map[string]any{}
	if r.Method == "POST" || r.Method == "PUT" {
		fields := "title description preconditions steps expected_result priority type assignee_id work_item_id"
		required := ""
		if r.Method == "POST" {
			fields += " project_id"
			required = "project_id title"
		} else {
			fields += " status"
		}
		var ok bool
		data, ok = testingBody(w, r, fields, required)
		if !ok {
			return nil, false
		}
		if !testingEnum(w, data, "priority", "critical high medium low") || !testingEnum(w, data, "type", "functional performance security usability api integration") || !testingEnum(w, data, "status", "draft ready passed failed blocked skipped") {
			return nil, false
		}
	}
	return data, true
}
