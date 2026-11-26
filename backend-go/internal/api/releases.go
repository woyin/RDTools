package api

import (
	"encoding/json"
	"fmt"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// testingBody validates allowed testing and release fields and reports missing required values.
func testingBody(w http.ResponseWriter, r *http.Request, allowed, required string) (map[string]any, bool) {
	var raw map[string]any
	if err := json.Unmarshal(readBody(r), &raw); err != nil || raw == nil {
		writeJSON(w, 422, errorBody{Detail: []any{}})
		return nil, false
	}
	out := map[string]any{}
	for _, key := range strings.Fields(allowed) {
		if value, ok := raw[key]; ok {
			out[key] = value
			if value == nil {
				continue
			}
			if strings.HasSuffix(key, "_id") {
				v, ok := value.(string)
				if !ok || !uuidPattern.MatchString(v) {
					writeFieldErrors(w, uuidField(bodyLoc(key), fmt.Sprint(value)))
					return nil, false
				}
			} else if key == "target_date" {
				v, ok := value.(string)
				if !ok {
					writeJSON(w, 422, errorBody{Detail: []any{}})
					return nil, false
				}
				if _, err := time.Parse("2006-01-02", v); err != nil {
					writeJSON(w, 422, errorBody{Detail: []any{}})
					return nil, false
				}
			} else if key == "released_at" || key == "started_at" || key == "completed_at" {
				v, valid := value.(string)
				if !valid {
					writeJSON(w, 422, errorBody{Detail: []any{}})
					return nil, false
				}
				if _, err := time.Parse(time.RFC3339Nano, v); err != nil {
					if _, err = time.Parse("2006-01-02T15:04:05.999999999", v); err != nil {
						writeJSON(w, 422, errorBody{Detail: []any{}})
						return nil, false
					}
				}
			} else if _, ok := value.(string); !ok {
				writeJSON(w, 422, errorBody{Detail: []any{}})
				return nil, false
			}
		}
	}
	for _, key := range strings.Fields(required) {
		if value, ok := out[key]; !ok || value == nil {
			writeFieldErrors(w, missingField("body", key))
			return nil, false
		}
	}
	return out, true
}
func testingPage(w http.ResponseWriter, r *http.Request) (int, int, bool) {
	skip, limit := 0, 50
	for key, target := range map[string]*int{"skip": &skip, "limit": &limit} {
		if value := r.URL.Query().Get(key); value != "" {
			n, err := strconv.Atoi(value)
			if err != nil || n < 0 || (key == "limit" && (n < 1 || n > 200)) {
				writeJSON(w, 422, errorBody{Detail: []any{}})
				return 0, 0, false
			}
			*target = n
		}
	}
	return skip, limit, true
}
func testingEnum(w http.ResponseWriter, data map[string]any, key, allowed string) bool {
	value, ok := data[key]
	if !ok || value == nil {
		return true
	}
	for _, candidate := range strings.Fields(allowed) {
		if value == candidate {
			return true
		}
	}
	writeJSON(w, 422, errorBody{Detail: []any{}})
	return false
}

// RegisterReleaseRoutes registers releases, release items, and release note drafts.
func (s *Server) RegisterReleaseRoutes(mux *http.ServeMux) {
	mux.HandleFunc("/api/v1/releases/", s.releaseEndpoint)
}

// releaseEndpoint resolves the project and checks release permissions before dispatching to a release or subresource.
func (s *Server) releaseEndpoint(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	parts := strings.Split(strings.TrimPrefix(r.URL.Path, "/api/v1/releases/"), "/")
	id := parts[0]
	if id != "" && !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("release_id"), id))
		return
	}
	project := ""
	var release map[string]any
	var err error
	if id != "" {
		release, err = s.store.ReleaseByID(r.Context(), id)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		project = release["project_id"].(string)
	}
	itemRoute := len(parts) >= 2 && parts[1] == "items"
	notes := len(parts) == 3 && parts[1] == "notes" && parts[2] == "draft"
	data, ok := releaseBody(w, r, id, itemRoute, notes)
	if !ok {
		return
	}
	if id == "" && r.Method == "POST" && !notes {
		project = data["project_id"].(string)
	}
	if id == "" && r.Method == "GET" {
		project = r.URL.Query().Get("project_id")
		if project == "" {
			writeDetail(w, 400, "project_id 必填", nil)
			return
		}
		if !uuidPattern.MatchString(project) {
			writeFieldErrors(w, uuidField(queryLoc("project_id"), project))
			return
		}
	}
	action := releaseAction(r.Method, id, notes)
	if err = authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), &project, authz.ResourceReleases, action); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	switch {
	case notes && r.Method == "POST":
		s.releaseNotesDraft(w, r, id, release)
	case itemRoute:
		s.releaseItems(w, r, id, parts, data)
	case len(parts) == 1:
		s.releaseResource(w, r, user, id, project, release, data)
	default:
		http.NotFound(w, r)
		return
	}
}

func (s *Server) releaseNotesDraft(w http.ResponseWriter, r *http.Request, id string, release map[string]any) {
	var result any
	var err error
	status := 200
	var request struct {
		Audience          string  `json:"audience"`
		IncludeRisks      bool    `json:"include_risks"`
		IncludeTestStatus bool    `json:"include_test_status"`
		ExtraNotes        *string `json:"extra_notes"`
	}
	request.Audience = "内部研发团队和业务干系人"
	request.IncludeRisks = true
	request.IncludeTestStatus = true
	if e := json.Unmarshal(readBody(r), &request); e != nil {
		writeJSON(w, 422, errorBody{Detail: []any{}})
		return
	}
	items, e := s.store.ListReleaseItems(r.Context(), id)
	if e != nil {
		s.writeWorkItemError(w, e)
		return
	}
	context := fmt.Sprintf("受众：%s\n发布名称：%v\n版本：%v\n状态：%v\n现有发布说明：%v", request.Audience, release["name"], release["version"], release["status"], release["release_notes"])
	if request.IncludeRisks {
		context += fmt.Sprintf("\n风险摘要：%v", release["risk_summary"])
	}
	if request.IncludeTestStatus {
		context += "\n验证状态：请根据发布项状态推断，并标注需要人工补充的地方。"
	}
	for _, item := range items {
		context += fmt.Sprintf("\n- %v | 状态：%v | 风险：%v | 备注：%v", item["title"], item["status"], item["risk"], item["notes"])
	}
	if request.ExtraNotes != nil {
		context += "\n补充说明：" + *request.ExtraNotes
	}
	client, e := ai.NewClient(s.cfg.AI)
	if e != nil {
		s.writeAIError(w, e)
		return
	}
	completion, e := client.ChatText(r.Context(), []ai.Message{{Role: "system", Content: "请根据上下文生成中文发布说明。"}, {Role: "user", Content: context}}, 4096)
	if e != nil {
		s.writeAIError(w, e)
		return
	}
	text := completion.Content
	if strings.TrimSpace(text) == "" {
		writeDetail(w, 502, "AI 发布说明格式无效", nil)
		return
	}
	_, err = s.store.SaveRelease(r.Context(), id, map[string]any{"release_notes": text})
	result = map[string]any{"release_id": id, "notes": text, "draft": text}
	s.testingWriteResponse(w, status, result, err)
}

func (s *Server) releaseItems(w http.ResponseWriter, r *http.Request, id string, parts []string, data map[string]any) {
	var result any
	var err error
	status := 200
	if !testingEnum(w, data, "status", "planned in_progress verified released blocked") {
		return
	}
	itemID := ""
	if len(parts) == 3 {
		itemID = parts[2]
		if !uuidPattern.MatchString(itemID) {
			writeFieldErrors(w, uuidField(pathLoc("item_id"), itemID))
			return
		}
		if _, e := s.store.ReleaseItemByID(r.Context(), id, itemID); e != nil {
			s.writeWorkItemError(w, e)
			return
		}
	}
	switch {
	case len(parts) == 2 && r.Method == "GET":
		result, err = s.store.ListReleaseItems(r.Context(), id)
	case len(parts) == 2 && r.Method == "POST":
		data["release_id"] = id
		if _, exists := data["status"]; !exists {
			data["status"] = "planned"
		}
		result, err = s.store.SaveReleaseItem(r.Context(), "", data)
		status = 201
	case itemID != "" && r.Method == "PUT":
		result, err = s.store.SaveReleaseItem(r.Context(), itemID, data)
	case itemID != "" && r.Method == "DELETE":
		err = s.store.DeleteReleaseItem(r.Context(), id, itemID)
		status = 204
	default:
		http.NotFound(w, r)
		return
	}
	s.testingWriteResponse(w, status, result, err)
}

func (s *Server) releaseResource(w http.ResponseWriter, r *http.Request, user store.User, id, project string, release, data map[string]any) {
	var result any
	var err error
	status := 200
	if !testingEnum(w, data, "status", "planning in_progress ready released cancelled") {
		return
	}
	switch r.Method {
	case "GET":
		if id != "" {
			result = release
		} else {
			skip, limit, valid := testingPage(w, r)
			if !valid {
				return
			}
			result, err = s.store.ListReleases(r.Context(), project, skip, limit)
		}
	case "POST":
		if id != "" {
			http.NotFound(w, r)
			return
		}
		if _, exists := data["status"]; !exists {
			data["status"] = "planning"
		}
		result, err = s.store.SaveRelease(r.Context(), "", data)
		status = 201
	case "PUT":
		if id == "" {
			http.NotFound(w, r)
			return
		}
		result, err = s.store.UpdateTestingLifecycle(r.Context(), principal(user), "release", id, data)
	case "DELETE":
		err = s.store.DeleteRelease(r.Context(), id)
		status = 204
	default:
		http.NotFound(w, r)
		return
	}
	s.testingWriteResponse(w, status, result, err)
}

func releaseBody(w http.ResponseWriter, r *http.Request, id string, itemRoute, notes bool) (map[string]any, bool) {
	data := map[string]any{}
	if (r.Method == "POST" || r.Method == "PUT") && !notes {
		fields := "name version description status target_date released_at owner_id release_notes risk_summary"
		required := ""
		if id == "" && r.Method == "POST" {
			fields += " project_id"
			required = "project_id name version"
		}
		if itemRoute {
			fields = "title status owner_id notes risk"
			if r.Method == "POST" {
				fields += " work_item_id"
				required = "title"
			}
		}
		var ok bool
		data, ok = testingBody(w, r, fields, required)
		if !ok {
			return nil, false
		}
	}
	return data, true
}

func (s *Server) testingWriteResponse(w http.ResponseWriter, status int, result any, err error) {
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

func releaseAction(method, id string, notes bool) string {
	action := authz.ActionView
	if method == "POST" && !notes {
		action = authz.ActionEdit
		if id == "" {
			action = authz.ActionCreate
		}
	} else if method == "PUT" {
		action = authz.ActionEdit
	} else if method == "DELETE" {
		action = authz.ActionDelete
	}
	return action
}
