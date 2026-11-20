package api

import "net/http"

// These compatibility endpoints intentionally return the reference's 410:
// requirements and issues have already been merged into work items.
func (s *Server) RegisterRetiredRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/requirements/{$}", s.retiredRequirements)
	mux.HandleFunc("POST /api/v1/requirements/{$}", s.retiredRequirements)
	mux.HandleFunc("GET /api/v1/requirements/{requirement_id}", s.retiredRequirements)
	mux.HandleFunc("PUT /api/v1/requirements/{requirement_id}", s.retiredRequirements)
	mux.HandleFunc("DELETE /api/v1/requirements/{requirement_id}", s.retiredRequirements)
	mux.HandleFunc("PATCH /api/v1/requirements/{requirement_id}/status", s.retiredRequirements)
	mux.HandleFunc("GET /api/v1/requirements/{requirement_id}/children", s.retiredRequirements)
	mux.HandleFunc("POST /api/v1/requirements/{requirement_id}/split", s.retiredRequirements)
	mux.HandleFunc("POST /api/v1/requirements/{requirement_id}/clarify", s.retiredRequirements)
	mux.HandleFunc("GET /api/v1/issues/{$}", s.retiredIssues)
	mux.HandleFunc("POST /api/v1/issues/{$}", s.retiredIssues)
	mux.HandleFunc("GET /api/v1/issues/{issue_id}", s.retiredIssues)
	mux.HandleFunc("PUT /api/v1/issues/{issue_id}", s.retiredIssues)
	mux.HandleFunc("PATCH /api/v1/issues/{issue_id}/status", s.retiredIssues)
	mux.HandleFunc("DELETE /api/v1/issues/{issue_id}", s.retiredIssues)
	mux.HandleFunc("POST /api/v1/issues/{issue_id}/triage", s.retiredIssues)
}
func (s *Server) retiredRequirements(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireUser(w, r); !ok {
		return
	}
	writeDetail(w, 410, "需求已并入事项：请改用 /api/v1/work-items（requirement_kind 非空即为需求）", nil)
}
func (s *Server) retiredIssues(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireUser(w, r); !ok {
		return
	}
	writeJSON(w, 410, errorBody{Detail: map[string]string{"code": "issues_retired", "message": "issues 已并入工作事项（缺陷 = type=bug）：请改用 /api/v1/work-items；历史 issue_key 仍可通过 GET /api/v1/work-items/by-key/{key} 解析"}})
}
