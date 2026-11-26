package api

import (
	"encoding/json"
	"net/http"
	"slices"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterProcessesRoutes registers process, template creation, and stage endpoints.
func (s *Server) RegisterProcessesRoutes(mux *http.ServeMux) {
	for _, pattern := range []string{"GET /{$}", "GET /{process_id}", "POST /{$}", "POST /from-template", "PUT /{process_id}", "DELETE /{process_id}", "POST /{process_id}/stages", "PUT /{process_id}/stages/{stage_id}", "DELETE /{process_id}/stages/{stage_id}"} {
		method, path, _ := strings.Cut(pattern, " ")
		mux.HandleFunc(method+" /api/v1/processes"+path, s.processEndpoint)
	}
}

var processMethodologies = []string{"waterfall", "scrum", "kanban", "hybrid"}
var processStageTypes = []string{"backlog", "analysis", "design", "development", "testing", "release", "operation", "custom"}

type processStageTemplate struct {
	name, kind, exit string
	wip              int
}

var processTemplates = map[string][]processStageTemplate{
	"waterfall": {{"需求分析", "analysis", "需求基线评审通过", 0}, {"概要设计", "design", "设计评审通过并完成风险识别", 0}, {"编码实现", "development", "代码评审通过并完成单元测试", 0}, {"系统测试", "testing", "测试报告通过，严重缺陷清零", 0}, {"发布上线", "release", "上线审批、发布说明和回滚方案齐备", 0}},
	"scrum":     {{"产品待办", "backlog", "", 0}, {"Sprint 待办", "analysis", "", 0}, {"开发中", "development", "", 5}, {"评审中", "testing", "", 3}, {"完成", "release", "", 0}},
	"kanban":    {{"待处理", "backlog", "", 0}, {"分析中", "analysis", "", 3}, {"开发中", "development", "", 5}, {"测试中", "testing", "", 4}, {"可发布", "release", "", 0}},
	"hybrid":    {{"阶段需求池", "backlog", "范围和优先级确认", 0}, {"方案设计", "design", "架构与计划评审通过", 0}, {"迭代交付", "development", "", 6}, {"集成验证", "testing", "质量门禁通过", 0}, {"发布运营", "operation", "上线复盘完成", 0}},
}

func processTemplateStages(methodology string) []map[string]any {
	var stages []map[string]any
	for i, stage := range processTemplates[methodology] {
		data := map[string]any{"name": stage.name, "stage_type": stage.kind, "sort_order": (i + 1) * 10}
		if stage.exit != "" {
			data["exit_criteria"] = stage.exit
		}
		if stage.wip != 0 {
			data["wip_limit"] = stage.wip
		}
		stages = append(stages, data)
	}
	return stages
}

func processFields(data map[string]any, fields ...string) map[string]any {
	result := make(map[string]any, len(fields))
	for _, key := range fields {
		if value, ok := data[key]; ok {
			result[key] = value
		}
	}
	return result
}

func processStringFields(data map[string]any, fields ...string) bool {
	for _, key := range fields {
		if value := data[key]; value != nil {
			if _, ok := value.(string); !ok {
				return false
			}
		}
	}
	return true
}

// processStageBody checks stage field types, stage kind, and the fields required on creation.
func processStageBody(data map[string]any, create bool) bool {
	if !processStringFields(data, "name", "stage_type", "description", "entry_criteria", "exit_criteria") {
		return false
	}
	if create {
		if data["name"] == nil {
			return false
		}
		if _, ok := data["stage_type"]; !ok {
			data["stage_type"] = "custom"
		}
		if _, ok := data["sort_order"]; !ok {
			data["sort_order"] = float64(0)
		}
		if data["stage_type"] == nil || data["sort_order"] == nil {
			return false
		}
	}
	if kind, ok := data["stage_type"].(string); ok && !slices.Contains(processStageTypes, kind) {
		return false
	}
	for _, key := range []string{"wip_limit", "sort_order"} {
		if value := data[key]; value != nil {
			n, ok := value.(float64)
			if !ok || n < -2147483648 || n > 2147483647 || n != float64(int32(n)) {
				return false
			}
		}
	}
	return true
}

func (s *Server) processEndpoint(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	id, stage := r.PathValue("process_id"), r.PathValue("stage_id")
	for key, value := range map[string]string{"process_id": id, "stage_id": stage} {
		if value != "" && !uuidPattern.MatchString(value) {
			writeFieldErrors(w, uuidField(pathLoc(key), value))
			return
		}
	}
	invalid := func() { writeJSON(w, 422, errorBody{Detail: []any{}}) }
	data := map[string]any{}
	if r.Method == http.MethodPost || r.Method == http.MethodPut {
		if err := json.Unmarshal(readBody(r), &data); err != nil || data == nil {
			invalid()
			return
		}
	}
	stageFields := []string{"name", "stage_type", "description", "entry_criteria", "exit_criteria", "wip_limit", "sort_order"}
	if id != "" && (stage != "" || r.Method == http.MethodPost) {
		data = processFields(data, stageFields...)
	} else {
		fields := []string{"name", "methodology", "description", "policy"}
		if id == "" {
			fields = append(fields, "project_id", "stages")
		} else {
			fields = append(fields, "status")
		}
		data = processFields(data, fields...)
	}
	s.processDispatch(w, r, user, id, stage, data, stageFields)
}

func (s *Server) processList(w http.ResponseWriter, r *http.Request, user store.User) {
	ctx := r.Context()
	var filter *string
	if r.URL.Query().Has("project_id") {
		project := r.URL.Query().Get("project_id")
		if !uuidPattern.MatchString(project) {
			writeFieldErrors(w, uuidField([]any{"query", "project_id"}, project))
			return
		}
		if err := authz.EnsureProjectPermission(ctx, s.poolQuerier(), principal(user), &project, authz.ResourceProjects, authz.ActionView); err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		filter = &project
	}
	result, err := s.store.ListProcesses(ctx, filter)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, result)
}

// processCreate validates the process and its stages. Creating from a template also requires project process edit access.
func (s *Server) processCreate(w http.ResponseWriter, r *http.Request, user store.User, data map[string]any, stageFields []string) {
	ctx := r.Context()
	invalid := func() { writeJSON(w, 422, errorBody{Detail: []any{}}) }
	project, ok := data["project_id"].(string)
	if !ok || !uuidPattern.MatchString(project) {
		writeFieldErrors(w, uuidField(bodyLoc("project_id"), project))
		return
	}
	template := strings.HasSuffix(r.URL.Path, "/from-template")
	if _, ok := data["methodology"]; !ok && !template {
		data["methodology"] = "scrum"
	}
	methodology, ok := data["methodology"].(string)
	if !ok || !slices.Contains(processMethodologies, methodology) || !processStringFields(data, "name", "description", "policy") {
		invalid()
		return
	}
	var stages []map[string]any
	if template {
		if err := authz.EnsureProjectPermission(ctx, s.poolQuerier(), principal(user), &project, authz.ResourceProcesses, authz.ActionEdit); err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		name, _ := data["name"].(string)
		if name == "" {
			name = methodology + " 研发流程"
		}
		data = map[string]any{"project_id": project, "methodology": methodology, "name": name, "status": "active", "description": "基于内置模板生成的研发流程"}
		stages = processTemplateStages(methodology)
	} else {
		if data["name"] == nil {
			writeFieldErrors(w, missingField("body", "name"))
			return
		}
		data["status"] = "draft"
		if raw, exists := data["stages"]; exists {
			entries, ok := raw.([]any)
			if !ok {
				invalid()
				return
			}
			for _, entry := range entries {
				stage, ok := entry.(map[string]any)
				if !ok || !processStageBody(stage, true) {
					invalid()
					return
				}
				stages = append(stages, processFields(stage, stageFields...))
			}
		}
	}
	result, err := s.store.CreateProcess(ctx, data, stages)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 201, result)
}

// processDispatch routes validated process requests to collection, detail, or stage operations.
func (s *Server) processDispatch(w http.ResponseWriter, r *http.Request, user store.User, id, stage string, data map[string]any, stageFields []string) {
	ctx := r.Context()
	invalid := func() { writeJSON(w, 422, errorBody{Detail: []any{}}) }
	var result any
	var err error
	status := 200
	switch {
	case r.Method == http.MethodGet && id == "":
		s.processList(w, r, user)
		return
	case r.Method == http.MethodGet:
		result, err = s.store.ProcessDetail(ctx, id)
	case r.Method == http.MethodPost && id == "":
		s.processCreate(w, r, user, data, stageFields)
		return
	case r.Method == http.MethodPost:
		if !processStageBody(data, true) {
			invalid()
			return
		}
		result, err = s.store.CreateProcessStage(ctx, id, data)
		status = 201
	case r.Method == http.MethodPut && stage != "":
		if !processStageBody(data, false) {
			invalid()
			return
		}
		result, err = s.store.UpdateProcessStage(ctx, id, stage, data)
	case r.Method == http.MethodPut:
		if !processStringFields(data, "name", "methodology", "status", "description", "policy") {
			invalid()
			return
		}
		if method, ok := data["methodology"].(string); ok && !slices.Contains(processMethodologies, method) {
			invalid()
			return
		}
		if state, ok := data["status"].(string); ok && !slices.Contains([]string{"draft", "active", "archived"}, state) {
			invalid()
			return
		}
		result, err = s.store.UpdateProcess(ctx, id, data)
	case r.Method == http.MethodDelete && stage != "":
		err = s.store.DeleteProcessStage(ctx, id, stage)
		status = 204
	case r.Method == http.MethodDelete:
		err = s.store.DeleteProcess(ctx, id)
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
