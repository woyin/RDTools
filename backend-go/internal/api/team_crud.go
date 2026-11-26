package api

import (
	"encoding/json"
	"errors"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"net/http"
)

type teamResponse struct {
	ID          string  `json:"id"`
	Name        string  `json:"name"`
	Key         string  `json:"key"`
	Description *string `json:"description"`
	Status      string  `json:"status"`
	PortfolioID *string `json:"portfolio_id"`
	CreatedAt   string  `json:"created_at"`
	UpdatedAt   string  `json:"updated_at"`
}

func teamJSON(t store.Team) teamResponse {
	return teamResponse{t.ID, t.Name, t.Key, t.Description, t.Status, t.PortfolioID, pythonDateTime(t.CreatedAt), pythonDateTime(t.UpdatedAt)}
}

type teamMemberResponse struct {
	ID        string  `json:"id"`
	TeamID    string  `json:"team_id"`
	UserID    string  `json:"user_id"`
	Role      string  `json:"role"`
	CreatedAt string  `json:"created_at"`
	Username  *string `json:"username"`
	FullName  *string `json:"full_name"`
}

func teamMemberJSON(m store.TeamMember) teamMemberResponse {
	return teamMemberResponse{m.ID, m.TeamID, m.UserID, m.Role, pythonDateTime(m.CreatedAt), m.Username, m.FullName}
}

// RegisterTeamCRUDRoutes registers the team collection, team details, and membership endpoints.
func (s *Server) RegisterTeamCRUDRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/teams/{$}", s.listTeams)
	mux.HandleFunc("POST /api/v1/teams/{$}", s.createTeam)
	mux.HandleFunc("GET /api/v1/teams/{team_id}", s.getTeam)
	mux.HandleFunc("PUT /api/v1/teams/{team_id}", s.updateTeam)
	mux.HandleFunc("GET /api/v1/teams/{team_id}/members", s.listTeamMembers)
	mux.HandleFunc("POST /api/v1/teams/{team_id}/members", s.addTeamMember)
	mux.HandleFunc("PUT /api/v1/teams/{team_id}/members/{user_id}", s.updateTeamMember)
	mux.HandleFunc("DELETE /api/v1/teams/{team_id}/members/{user_id}", s.removeTeamMember)
}
func (s *Server) teamUser(w http.ResponseWriter, r *http.Request, operation string) bool {
	user, ok := s.requireUser(w, r)
	if !ok {
		return false
	}
	if operation != "" && user.Role != "admin" && user.Role != "manager" {
		writeDetail(w, 403, "仅管理员或经理可"+operation, nil)
		return false
	}
	return true
}
func teamPathID(w http.ResponseWriter, r *http.Request, name string) (string, bool) {
	id := r.PathValue(name)
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc(name), id))
		return "", false
	}
	return id, true
}
func (s *Server) teamError(w http.ResponseWriter, err error, missing string) {
	if errors.Is(err, pgx.ErrNoRows) {
		writeDetail(w, 404, missing, nil)
	} else {
		s.writeWorkItemError(w, err)
	}
}
func (s *Server) listTeams(w http.ResponseWriter, r *http.Request) {
	if !s.teamUser(w, r, "") {
		return
	}
	var portfolio *string
	if r.URL.Query().Has("portfolio_id") {
		id := r.URL.Query().Get("portfolio_id")
		if !uuidPattern.MatchString(id) {
			writeFieldErrors(w, uuidField(queryLoc("portfolio_id"), id))
			return
		}
		portfolio = &id
	}
	teams, err := s.store.Teams(r.Context(), portfolio)
	if err != nil {
		s.teamError(w, err, "团队不存在")
		return
	}
	out := make([]teamResponse, 0, len(teams))
	for _, t := range teams {
		out = append(out, teamJSON(t))
	}
	writeJSON(w, 200, out)
}
func (s *Server) getTeam(w http.ResponseWriter, r *http.Request) {
	if !s.teamUser(w, r, "") {
		return
	}
	id, ok := teamPathID(w, r, "team_id")
	if !ok {
		return
	}
	team, err := s.store.Team(r.Context(), id)
	if err != nil {
		s.teamError(w, err, "团队不存在")
		return
	}
	writeJSON(w, 200, teamJSON(team))
}

// decodeTeam validates team fields and applies the create and update null rules.
func decodeTeam(w http.ResponseWriter, r *http.Request, create bool) (map[string]any, bool) {
	raw, err := decodeRawObject(readBody(r))
	if err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return nil, false
	}
	if raw == nil {
		writeFieldErrors(w, missingField("body"))
		return nil, false
	}
	values := map[string]any{}
	problems := []fieldError{}
	for _, name := range []string{"name", "key", "description", "status", "portfolio_id"} {
		value, present := raw[name]
		if !present {
			if create && (name == "name" || name == "key") {
				problems = append(problems, missingField("body", name))
			}
			continue
		}
		if isNull(value) && (!create || name == "description" || name == "portfolio_id") {
			values[name] = nil
			continue
		}
		var text string
		if isNull(value) || json.Unmarshal(value, &text) != nil {
			problems = append(problems, fieldError{Type: "string_type", Loc: bodyLoc(name), Msg: "Input should be a valid string"})
			continue
		}
		if name == "status" && !containsString([]string{"active", "archived"}, text) {
			problems = append(problems, enumField(bodyLoc(name), text, []string{"active", "archived"}))
			continue
		}
		if name == "portfolio_id" && !uuidPattern.MatchString(text) {
			problems = append(problems, uuidField(bodyLoc(name), text))
			continue
		}
		values[name] = text
	}
	if len(problems) > 0 {
		writeFieldErrors(w, problems...)
		return nil, false
	}
	return values, true
}
func (s *Server) createTeam(w http.ResponseWriter, r *http.Request) {
	if !s.teamUser(w, r, "创建团队") {
		return
	}
	values, ok := decodeTeam(w, r, true)
	if !ok {
		return
	}
	t := store.Team{Name: values["name"].(string), Key: values["key"].(string), Status: "active"}
	if v, ok := values["description"].(string); ok {
		t.Description = &v
	}
	if v, ok := values["portfolio_id"].(string); ok {
		t.PortfolioID = &v
	}
	if v, ok := values["status"].(string); ok {
		t.Status = v
	}
	row, err := s.store.CreateTeam(r.Context(), t)
	if err != nil {
		s.teamError(w, err, "团队不存在")
		return
	}
	writeJSON(w, 201, teamJSON(row))
}
func (s *Server) updateTeam(w http.ResponseWriter, r *http.Request) {
	if !s.teamUser(w, r, "更新团队") {
		return
	}
	id, ok := teamPathID(w, r, "team_id")
	if !ok {
		return
	}
	values, ok := decodeTeam(w, r, false)
	if !ok {
		return
	}
	row, err := s.store.UpdateTeam(r.Context(), id, values)
	if err != nil {
		s.teamError(w, err, "团队不存在")
		return
	}
	writeJSON(w, 200, teamJSON(row))
}
func (s *Server) listTeamMembers(w http.ResponseWriter, r *http.Request) {
	if !s.teamUser(w, r, "") {
		return
	}
	team, ok := teamPathID(w, r, "team_id")
	if !ok {
		return
	}
	rows, err := s.store.TeamMembers(r.Context(), team)
	if err != nil {
		s.teamError(w, err, "团队成员不存在")
		return
	}
	out := make([]teamMemberResponse, 0, len(rows))
	for _, m := range rows {
		out = append(out, teamMemberJSON(m))
	}
	writeJSON(w, 200, out)
}
func decodeTeamMember(w http.ResponseWriter, r *http.Request, create bool) (string, string, bool) {
	raw, err := decodeRawObject(readBody(r))
	if err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return "", "", false
	}
	user := ""
	role := "member"
	if create {
		value, present := raw["user_id"]
		if !present {
			writeFieldErrors(w, missingField("body", "user_id"))
			return "", "", false
		}
		if json.Unmarshal(value, &user) != nil || !uuidPattern.MatchString(user) {
			writeFieldErrors(w, uuidField(bodyLoc("user_id"), user))
			return "", "", false
		}
	}
	if value, present := raw["role"]; present {
		if isNull(value) || json.Unmarshal(value, &role) != nil || !containsString(memberRoles, role) {
			writeFieldErrors(w, enumField(bodyLoc("role"), string(value), memberRoles))
			return "", "", false
		}
	} else if !create {
		writeFieldErrors(w, missingField("body", "role"))
		return "", "", false
	}
	return user, role, true
}
func (s *Server) addTeamMember(w http.ResponseWriter, r *http.Request) {
	if !s.teamUser(w, r, "管理团队成员") {
		return
	}
	team, ok := teamPathID(w, r, "team_id")
	if !ok {
		return
	}
	user, role, ok := decodeTeamMember(w, r, true)
	if !ok {
		return
	}
	m, err := s.store.CreateTeamMember(r.Context(), team, user, role)
	if err != nil {
		s.teamError(w, err, "团队成员不存在")
		return
	}
	writeJSON(w, 201, teamMemberJSON(m))
}
func (s *Server) updateTeamMember(w http.ResponseWriter, r *http.Request) {
	s.mutateTeamMember(w, r, false)
}
func (s *Server) removeTeamMember(w http.ResponseWriter, r *http.Request) {
	s.mutateTeamMember(w, r, true)
}
func (s *Server) mutateTeamMember(w http.ResponseWriter, r *http.Request, remove bool) {
	if !s.teamUser(w, r, "管理团队成员") {
		return
	}
	team, ok := teamPathID(w, r, "team_id")
	if !ok {
		return
	}
	user, ok := teamPathID(w, r, "user_id")
	if !ok {
		return
	}
	if remove {
		if err := s.store.DeleteTeamMember(r.Context(), team, user); err != nil {
			s.teamError(w, err, "团队成员不存在")
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(204)
		return
	}
	_, role, ok := decodeTeamMember(w, r, false)
	if !ok {
		return
	}
	m, err := s.store.UpdateTeamMember(r.Context(), team, user, role)
	if err != nil {
		s.teamError(w, err, "团队成员不存在")
		return
	}
	writeJSON(w, 200, teamMemberJSON(m))
}
