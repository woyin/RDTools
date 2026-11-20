package api

import "net/http"

// RegisterAIRemainingRoutes mounts the active and retired AI endpoints in this partition.
func (s *Server) RegisterAIRemainingRoutes(mux *http.ServeMux) {
	s.registerAIAnalysisRoutes(mux)
	s.registerAIReportRoutes(mux)
	for route, message := range map[string]string{
		"clarify":                   "请使用事项详情中的需求完善草稿：POST /work-items/{id}/ai/refinement-drafts。",
		"brainstorm":                "请使用事项详情中的需求完善草稿：POST /work-items/{id}/ai/refinement-drafts。",
		"split":                     "请使用事项详情中的拆分草稿：POST /work-items/{id}/ai/decomposition-drafts。",
		"suggest-assignment":        "请使用事项详情中的项目分诊草稿接口。",
		"semantic-search":           "请使用项目内自然语言查询：POST /search/nl-query。",
		"stream":                    "请使用项目内助手：POST /ai/chat。",
		"generate-test-cases":       "该接口不绑定项目且不计用量，已下线。",
		"assess-release-readiness":  "该接口不绑定项目且不计用量，已下线。",
		"analyze-test-failure":      "该接口不绑定项目且不计用量，已下线。",
		"review-code":               "该接口不绑定项目且不计用量，已下线。",
		"plan-sprint":               "该接口不绑定项目且不计用量，已下线。",
		"suggest-automations":       "该接口不绑定项目且不计用量，已下线。",
		"link-code-to-requirements": "该接口不绑定项目且不计用量，已下线。",
	} {
		s.registerRetiredAIRoute(mux, route, map[string]string{"code": "endpoint_retired", "message": message})
	}
	for route, message := range map[string]string{
		"retrospective": "请使用 /ai/project-reports/drafts 创建有数据来源并需确认发布的回顾草稿",
		"daily-report":  "请使用 /ai/project-reports/drafts 创建项目范围内的站会草稿",
		"weekly-report": "请使用 /ai/project-reports/drafts 创建项目范围内的周报草稿",
	} {
		s.registerRetiredAIRoute(mux, route, message)
	}
}

func (s *Server) registerRetiredAIRoute(mux *http.ServeMux, route string, detail any) {
	mux.HandleFunc("POST /api/v1/ai/"+route, func(w http.ResponseWriter, r *http.Request) {
		if configured, _ := configuredProvider(s.cfg.AI); !configured {
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{
				"code":    "ai_not_configured",
				"message": "AI 服务未配置：请设置模型 API Key 或启用 ai.stub_responses",
			})
			return
		}
		if route == "suggest-assignment" {
			if _, ok := s.requireDraftUser(w, r); !ok {
				return
			}
		}
		writeJSON(w, http.StatusGone, errorBody{Detail: detail})
	})
}
