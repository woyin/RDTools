package api

import (
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterTestRunRoutes registers test runs, results, defect lookup, and summaries.
func (s *Server) RegisterTestRunRoutes(mux *http.ServeMux) {
	mux.HandleFunc("/api/v1/test-runs/", s.testRunEndpoint)
}

// testRunEndpoint loads the run and validates the payload before checking testing permissions and dispatching to the requested resource.
func (s *Server) testRunEndpoint(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	parts := strings.Split(strings.TrimPrefix(r.URL.Path, "/api/v1/test-runs/"), "/")
	id := parts[0]
	if id == "by-defect" && len(parts) == 2 && r.Method == "GET" {
		s.testRunByDefect(w, r, user, parts)
		return
	}
	if id != "" && !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("run_id"), id))
		return
	}
	project := ""
	var run map[string]any
	var err error
	if id != "" {
		run, err = s.store.TestRunByID(r.Context(), id, r.Method == "GET" && len(parts) == 1)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		project = run["project_id"].(string)
	}
	resultRoute := len(parts) >= 2 && parts[1] == "results"
	summaryRoute := len(parts) >= 2 && parts[1] == "summary"
	data, initial, createBug, ok := testRunBody(w, r, id, resultRoute, summaryRoute)
	if !ok {
		return
	}
	if id == "" && r.Method == "POST" && !summaryRoute {
		project = data["project_id"].(string)
	}
	if id == "" && r.Method == "GET" {
		project = r.URL.Query().Get("project_id")
	}
	if !s.testRunAuthorize(w, r, user, id, project, summaryRoute, len(parts)) {
		return
	}
	switch {
	case resultRoute:
		s.testRunResults(w, r, user, id, parts, data, createBug)
	case summaryRoute:
		s.testRunSummaryEndpoint(w, r, user, run, parts)
		return
	case len(parts) == 1:
		s.testRunResource(w, r, user, id, run, data, initial)
	default:
		http.NotFound(w, r)
		return
	}
}

func (s *Server) testRunResults(w http.ResponseWriter, r *http.Request, user store.User, id string, parts []string, data map[string]any, createBug bool) {
	var result any
	var err error
	status := 200
	resultID := ""
	if len(parts) == 3 {
		resultID = parts[2]
		if !uuidPattern.MatchString(resultID) {
			writeFieldErrors(w, uuidField(pathLoc("result_id"), resultID))
			return
		}
		if _, err = s.store.TestRunResultByID(r.Context(), id, resultID); err != nil {
			s.writeWorkItemError(w, err)
			return
		}
	}
	switch {
	case len(parts) == 2 && r.Method == "GET":
		result, err = s.store.ListTestRunResults(r.Context(), id)
	case len(parts) == 2 && r.Method == "POST":
		if _, exists := data["status"]; !exists {
			data["status"] = "not_run"
		}
		data["executed_by_id"] = user.ID
		data["executed_at"] = time.Now().UTC()
		result, err = s.store.CreateTestRunResult(r.Context(), user.ID, user.Role == "admin", id, data, createBug)
		status = 201
	case resultID != "" && r.Method == "PUT":
		if value, present := data["status"]; present && value != "not_run" {
			data["executed_by_id"] = user.ID
			data["executed_at"] = time.Now().UTC()
		}
		result, err = s.store.UpdateTestResultLifecycle(r.Context(), user.ID, resultID, data)
	default:
		http.NotFound(w, r)
		return
	}
	s.testingWriteResponse(w, status, result, err)
}

func (s *Server) testRunResource(w http.ResponseWriter, r *http.Request, user store.User, id string, run, data map[string]any, initial []map[string]any) {
	var result any
	var err error
	status := 200
	switch r.Method {
	case "GET":
		if id != "" {
			result = run
		} else {
			filters := map[string]any{}
			for _, key := range []string{"project_id", "work_item_id", "release_id", "sprint_id"} {
				if value := r.URL.Query().Get(key); value != "" {
					if !uuidPattern.MatchString(value) {
						writeFieldErrors(w, uuidField(queryLoc(key), value))
						return
					}
					filters[key] = value
				}
			}
			result, err = s.store.ListTestRuns(r.Context(), filters)
		}
	case "POST":
		if id != "" {
			http.NotFound(w, r)
			return
		}
		if _, present := data["status"]; !present {
			data["status"] = "planned"
		}
		result, err = s.store.CreateTestRun(r.Context(), data, initial)
		status = 201
	case "PUT":
		if id == "" {
			http.NotFound(w, r)
			return
		}
		result, err = s.store.UpdateTestingLifecycle(r.Context(), principal(user), "test_run", id, data)
	case "DELETE":
		if id == "" {
			http.NotFound(w, r)
			return
		}
		err = s.store.DeleteTestRun(r.Context(), id)
		status = 204
	default:
		http.NotFound(w, r)
		return
	}
	s.testingWriteResponse(w, status, result, err)
}

func (s *Server) testRunByDefect(w http.ResponseWriter, r *http.Request, user store.User, parts []string) {
	if !uuidPattern.MatchString(parts[1]) {
		writeFieldErrors(w, uuidField(pathLoc("bug_work_item_id"), parts[1]))
		return
	}
	run, err := s.store.TestRunDefectOrigin(r.Context(), parts[1])
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if run == nil {
		writeDetail(w, 404, "未找到来源测试执行", nil)
		return
	}
	project := run["project_id"].(string)
	if err = authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), &project, authz.ResourceTesting, authz.ActionView); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"run_id": run["id"], "name": run["name"]})
}

// testRunBody decodes write payloads for runs and results, including initial results and the defect creation flag.
func testRunBody(w http.ResponseWriter, r *http.Request, id string, resultRoute, summaryRoute bool) (map[string]any, []map[string]any, bool, bool) {
	data := map[string]any{}
	initial := []map[string]any{}
	createBug := false
	if resultRoute && r.Method == "POST" {
		raw := readBody(r)
		var body struct {
			CreateBug bool `json:"create_bug_on_failure"`
		}
		if e := json.Unmarshal(raw, &body); e != nil {
			writeJSON(w, 422, errorBody{Detail: []any{}})
			return nil, nil, false, false
		}
		createBug = body.CreateBug
		r.Body = io.NopCloser(bytes.NewReader(raw))
	}
	if (r.Method == "POST" || r.Method == "PUT") && !summaryRoute {
		fields := "name description status sprint_id release_id owner_id started_at completed_at summary"
		required := ""
		if id == "" && r.Method == "POST" {
			fields += " project_id work_item_id"
			required = "project_id name"
			raw := readBody(r)
			var request map[string]json.RawMessage
			if e := json.Unmarshal(raw, &request); e != nil {
				writeJSON(w, 422, errorBody{Detail: []any{}})
				return nil, nil, false, false
			}
			if value, exists := request["results"]; exists {
				var list []json.RawMessage
				if e := json.Unmarshal(value, &list); e != nil {
					writeJSON(w, 422, errorBody{Detail: []any{}})
					return nil, nil, false, false
				}
				for _, entry := range list {
					nested := r.Clone(r.Context())
					nested.Body = io.NopCloser(bytes.NewReader(entry))
					d, valid := testingBody(w, nested, "test_case_id work_item_id status actual_result failure_analysis", "")
					if !valid || !testingEnum(w, d, "status", "not_run passed failed blocked skipped") {
						return nil, nil, false, false
					}
					initial = append(initial, d)
				}
			}
			r.Body = io.NopCloser(bytes.NewReader(raw))
		}
		if resultRoute {
			fields = "status actual_result failure_analysis"
			if r.Method == "POST" {
				fields += " test_case_id work_item_id"
			}
		}
		var ok bool
		data, ok = testingBody(w, r, fields, required)
		if !ok {
			return nil, nil, false, false
		}
		if !resultRoute && !testingEnum(w, data, "status", "planned in_progress completed blocked cancelled") {
			return nil, nil, false, false
		}
		if resultRoute && !testingEnum(w, data, "status", "not_run passed failed blocked skipped") {
			return nil, nil, false, false
		}
	}
	return data, initial, createBug, true
}

func (s *Server) testRunAuthorize(w http.ResponseWriter, r *http.Request, user store.User, id, project string, summaryRoute bool, partCount int) bool {
	if project != "" {
		if !uuidPattern.MatchString(project) {
			writeFieldErrors(w, uuidField(queryLoc("project_id"), project))
			return false
		}
		action := authz.ActionView
		if r.Method == "POST" {
			action = authz.ActionCreate
			if id != "" {
				action = authz.ActionEdit
			}
			if summaryRoute && partCount == 2 {
				action = authz.ActionView
			}
		} else if r.Method == "PUT" {
			action = authz.ActionEdit
		} else if r.Method == "DELETE" {
			action = authz.ActionDelete
		}
		if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), &project, authz.ResourceTesting, action); err != nil {
			s.writeWorkItemError(w, err)
			return false
		}
	}
	return true
}
