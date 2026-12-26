package api

import (
	"errors"
	"net/http"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterProjectCRUDRoutes covers the independently implemented project
// endpoints. ai-features belongs to RegisterAIStatusRoutes. Starting coding
// agent runs is deliberately not registered: the Go ACP/execution service
// and its workspace/context safety contract do not exist yet.
func (s *Server) RegisterProjectCRUDRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/projects/{$}", s.projectCRUDList)
	mux.HandleFunc("POST /api/v1/projects/{$}", s.projectCRUDCreate)
	for _, method := range []string{"GET", "PUT", "DELETE"} {
		mux.HandleFunc(method+" /api/v1/projects/{project_id}", s.projectCRUDProject)
	}
	for _, method := range []string{"GET", "PUT"} {
		mux.HandleFunc(method+" /api/v1/projects/{project_id}/ai-settings", s.projectCRUDAISettings)
	}
	mux.HandleFunc("GET /api/v1/projects/{project_id}/workload", s.projectCRUDWorkload)
	mux.HandleFunc("GET /api/v1/projects/{project_id}/timeline", s.projectCRUDTimeline)
	for _, method := range []string{"GET", "POST"} {
		mux.HandleFunc(method+" /api/v1/projects/{project_id}/milestones", s.projectCRUDMilestones)
	}
	for _, method := range []string{"PUT", "DELETE"} {
		mux.HandleFunc(method+" /api/v1/projects/{project_id}/milestones/{milestone_id}", s.projectCRUDMilestones)
	}
	for _, method := range []string{"GET", "POST"} {
		mux.HandleFunc(method+" /api/v1/projects/{project_id}/teams", s.projectCRUDTeams)
	}
	mux.HandleFunc("DELETE /api/v1/projects/{project_id}/teams/{team_id}", s.projectCRUDTeams)
	mux.HandleFunc("GET /api/v1/projects/{project_id}/overview", s.projectCRUDOverview)
	for _, method := range []string{"GET", "POST"} {
		mux.HandleFunc(method+" /api/v1/projects/{project_id}/starter-templates", s.starterTemplates)
	}
	for _, resource := range []string{"repositories", "coding-agent-runs", "approvals"} {
		mux.HandleFunc("GET /api/v1/projects/{project_id}/"+resource, s.projectCRUDResources)
	}
}
func (s *Server) projectCRUDError(w http.ResponseWriter, err error) {
	var detail store.ProjectCRUDDetailError
	if errors.As(err, &detail) {
		writeJSON(w, detail.Status, errorBody{Detail: detail.Detail})
		return
	}
	if errors.Is(err, store.ErrTemplateUnavailable) {
		writeFieldErrors(w, invalidValue(bodyLoc("template_id"), nil, "项目模板不存在或已停用"))
		return
	}
	s.writeWorkItemError(w, err)
}
func (s *Server) projectCRUDUser(w http.ResponseWriter, r *http.Request) (store.User, bool) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return user, false
	}
	return user, true
}
func projectCRUDPath(w http.ResponseWriter, r *http.Request, name string) (string, bool) {
	text := r.PathValue(name)
	id, ok := projectCRUDUUID(text)
	if !ok {
		writeFieldErrors(w, uuidField(pathLoc(name), text))
	}
	return id, ok
}
func (s *Server) projectCRUDIdentity(w http.ResponseWriter, r *http.Request) (authz.Principal, string, bool) {
	user, ok := s.projectCRUDUser(w, r)
	if !ok {
		return authz.Principal{}, "", false
	}
	id, ok := projectCRUDPath(w, r, "project_id")
	return principal(user), id, ok
}
func (s *Server) projectCRUDList(w http.ResponseWriter, r *http.Request) {
	user, ok := s.projectCRUDUser(w, r)
	if !ok {
		return
	}
	var portfolio, status *string
	if r.URL.Query().Has("portfolio_id") {
		text := r.URL.Query().Get("portfolio_id")
		id, ok := projectCRUDUUID(text)
		if !ok {
			writeFieldErrors(w, uuidField(queryLoc("portfolio_id"), text))
			return
		}
		portfolio = &id
	}
	if r.URL.Query().Has("status_") {
		value := r.URL.Query().Get("status_")
		valid := false
		for _, allowed := range projectCRUDStatuses {
			valid = valid || value == allowed
		}
		if !valid {
			writeFieldErrors(w, enumField(queryLoc("status_"), value, projectCRUDStatuses))
			return
		}
		status = &value
	}
	skip, problem := readQueryInt(r, "skip", 0, 0, int(^uint(0)>>1))
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	limit, problem := readQueryInt(r, "limit", 50, 1, 200)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	result, err := s.store.ProjectCRUDList(r.Context(), principal(user), portfolio, status, skip, limit)
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	writeJSON(w, 200, result)
}
func (s *Server) projectCRUDCreate(w http.ResponseWriter, r *http.Request) {
	user, ok := s.projectCRUDUser(w, r)
	if !ok {
		return
	}
	data, ok := decodeProjectCRUDBody(w, r, "project", true)
	if !ok {
		return
	}
	result, err := s.store.ProjectCRUDCreate(r.Context(), principal(user), data)
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	writeJSON(w, 201, result)
}
func (s *Server) projectCRUDProject(w http.ResponseWriter, r *http.Request) {
	p, id, ok := s.projectCRUDIdentity(w, r)
	if !ok {
		return
	}
	if r.Method == http.MethodGet {
		result, err := s.store.ProjectCRUDGet(r.Context(), p, id, authz.ActionView)
		if err != nil {
			s.projectCRUDError(w, err)
			return
		}
		writeJSON(w, 200, result)
		return
	}
	var data map[string]any
	if r.Method == http.MethodPut {
		data, ok = decodeProjectCRUDBody(w, r, "project", false)
		if !ok {
			return
		}
	}
	result, err := s.store.ProjectCRUDMutate(r.Context(), p, id, data, r.Method == http.MethodDelete)
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	if r.Method == http.MethodDelete {
		w.WriteHeader(204)
		return
	}
	writeJSON(w, 200, result)
}
func (s *Server) projectCRUDMilestones(w http.ResponseWriter, r *http.Request) {
	p, id, ok := s.projectCRUDIdentity(w, r)
	if !ok {
		return
	}
	if r.Method == http.MethodGet {
		result, err := s.store.ProjectCRUDMilestones(r.Context(), p, id)
		if err != nil {
			s.projectCRUDError(w, err)
			return
		}
		writeJSON(w, 200, result)
		return
	}
	milestone := ""
	if r.Method != http.MethodPost {
		milestone, ok = projectCRUDPath(w, r, "milestone_id")
		if !ok {
			return
		}
	}
	var data map[string]any
	if r.Method != http.MethodDelete {
		data, ok = decodeProjectCRUDBody(w, r, "milestone", r.Method == http.MethodPost)
		if !ok {
			return
		}
	}
	result, err := s.store.ProjectCRUDMilestoneWrite(r.Context(), p, id, milestone, data, r.Method == http.MethodDelete)
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	if r.Method == http.MethodDelete {
		w.WriteHeader(204)
		return
	}
	status := 200
	if r.Method == http.MethodPost {
		status = 201
	}
	writeJSON(w, status, result)
}
func (s *Server) projectCRUDTeams(w http.ResponseWriter, r *http.Request) {
	p, id, ok := s.projectCRUDIdentity(w, r)
	if !ok {
		return
	}
	if r.Method == http.MethodGet {
		result, err := s.store.ProjectCRUDTeams(r.Context(), p, id)
		if err != nil {
			s.projectCRUDError(w, err)
			return
		}
		writeJSON(w, 200, result)
		return
	}
	team, role := "", "member"
	if r.Method == http.MethodDelete {
		team, ok = projectCRUDPath(w, r, "team_id")
		if !ok {
			return
		}
	} else {
		data, ok := decodeProjectCRUDBody(w, r, "team", true)
		if !ok {
			return
		}
		team = data["team_id"].(string)
		role = data["role"].(string)
	}
	result, err := s.store.ProjectCRUDTeamWrite(r.Context(), p, id, team, role, r.Method == http.MethodDelete)
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	if r.Method == http.MethodDelete {
		w.WriteHeader(204)
		return
	}
	writeJSON(w, 201, result)
}
func (s *Server) projectCRUDOverview(w http.ResponseWriter, r *http.Request) {
	p, id, ok := s.projectCRUDIdentity(w, r)
	if !ok {
		return
	}
	result, err := s.store.ProjectCRUDOverview(r.Context(), p, id)
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	writeJSON(w, 200, result)
}
func (s *Server) projectCRUDResources(w http.ResponseWriter, r *http.Request) {
	p, id, ok := s.projectCRUDIdentity(w, r)
	if !ok {
		return
	}
	resource := r.URL.Path[strings.LastIndex(r.URL.Path, "/")+1:]
	limit := 50
	if resource == "coding-agent-runs" {
		var problem *fieldError
		limit, problem = readQueryInt(r, "limit", 50, 1, 200)
		if problem != nil {
			writeFieldErrors(w, *problem)
			return
		}
	}
	result, err := s.store.ProjectCRUDResources(r.Context(), p, id, resource, limit)
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	writeJSON(w, 200, result)
}
func (s *Server) projectCRUDTimeline(w http.ResponseWriter, r *http.Request) {
	p, id, ok := s.projectCRUDIdentity(w, r)
	if !ok {
		return
	}
	result, err := s.store.ProjectCRUDTimeline(r.Context(), p, id)
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	writeJSON(w, 200, result)
}
func (s *Server) projectCRUDWorkload(w http.ResponseWriter, r *http.Request) {
	p, id, ok := s.projectCRUDIdentity(w, r)
	if !ok {
		return
	}
	now := time.Now()
	today := time.Date(now.Year(), now.Month(), now.Day(), 0, 0, 0, 0, time.UTC)
	dates := map[string]time.Time{"date_from": today, "as_of": today}
	for _, name := range []string{"date_from", "date_to", "as_of"} {
		if r.URL.Query().Has(name) {
			text := r.URL.Query().Get(name)
			date, err := time.Parse(time.DateOnly, text)
			if err != nil {
				writeFieldErrors(w, dateField(queryLoc(name), text))
				return
			}
			dates[name] = date
		}
	}
	from, to, asOf := dates["date_from"], dates["date_to"], dates["as_of"]
	if to.IsZero() {
		to = from.AddDate(0, 0, 13)
	}
	if from.After(to) {
		writeDetail(w, 422, "开始日期不能晚于结束日期", nil)
		return
	}
	if to.Sub(from) > 366*24*time.Hour {
		writeDetail(w, 422, "负荷查询区间不能超过 367 天", nil)
		return
	}
	result, err := s.store.ProjectCRUDWorkload(r.Context(), p, id, from, to, asOf)
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	writeJSON(w, 200, result)
}
func (s *Server) projectCRUDAISettings(w http.ResponseWriter, r *http.Request) {
	p, id, ok := s.projectCRUDIdentity(w, r)
	if !ok {
		return
	}
	var data map[string]any
	if r.Method == http.MethodPut {
		data, ok = decodeProjectCRUDAISettings(w, r)
		if !ok {
			return
		}
	}
	result, err := s.store.ProjectCRUDSettings(r.Context(), p, id, data)
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	writeJSON(w, 200, result)
}
