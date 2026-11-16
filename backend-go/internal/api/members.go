package api

import (
	"encoding/json"
	"errors"
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// Project membership and candidate-user endpoints. The reference is
// app/teams/router.py.
var memberRoles = []string{"owner", "admin", "member", "viewer"}

type memberResponse struct {
	ID        string  `json:"id"`
	ProjectID string  `json:"project_id"`
	UserID    string  `json:"user_id"`
	Role      string  `json:"role"`
	CreatedAt string  `json:"created_at"`
	Username  *string `json:"username"`
	FullName  *string `json:"full_name"`
	Email     *string `json:"email"`
	UserKind  string  `json:"user_kind"`
}

func toMemberResponse(member store.ProjectMember) memberResponse {
	return memberResponse{
		ID:        member.ID,
		ProjectID: member.ProjectID,
		UserID:    member.UserID,
		Role:      member.Role,
		CreatedAt: pythonDateTime(member.CreatedAt),
		Username:  member.Username,
		FullName:  member.FullName,
		Email:     member.Email,
		UserKind:  member.UserKind,
	}
}

type projectUserResponse struct {
	ID       string  `json:"id"`
	Username string  `json:"username"`
	Email    string  `json:"email"`
	FullName *string `json:"full_name"`
	Role     string  `json:"role"`
	UserKind string  `json:"user_kind"`
}

func toProjectUserResponse(user store.ProjectUser) projectUserResponse {
	return projectUserResponse{
		ID:       user.ID,
		Username: user.Username,
		Email:    user.Email,
		FullName: user.FullName,
		Role:     user.Role,
		UserKind: user.UserKind,
	}
}

// projectGuard runs one authz check and writes the reference's 403 body.
func (s *Server) projectGuard(
	w http.ResponseWriter, r *http.Request, user store.User, projectID *string, resource, action string,
) bool {
	err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), projectID, resource, action)
	switch {
	case err == nil:
		return true
	case errors.Is(err, authz.ErrNotProjectMember), errors.Is(err, authz.ErrProjectNotFound):
		writeDetail(w, http.StatusForbidden, "当前用户不是项目成员", nil)
	case errors.Is(err, authz.ErrPermissionDenied):
		writeDetail(w, http.StatusForbidden, "当前角色没有执行该操作的权限", nil)
	default:
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
	}
	return false
}

// pathProjectID validates the project_id path parameter.
func pathProjectID(w http.ResponseWriter, r *http.Request) (string, bool) {
	projectID := r.PathValue("projectID")
	if !uuidPattern.MatchString(projectID) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), projectID))
		return "", false
	}
	return projectID, true
}

// queryProjectID validates a required project_id query parameter.
func queryProjectID(w http.ResponseWriter, r *http.Request) (*string, bool) {
	values, present := r.URL.Query()["project_id"]
	if !present || len(values) == 0 {
		writeFieldErrors(w, missingField("query", "project_id"))
		return nil, false
	}
	projectID := values[0]
	if !uuidPattern.MatchString(projectID) {
		writeFieldErrors(w, uuidField(queryLoc("project_id"), projectID))
		return nil, false
	}
	return &projectID, true
}

// listProjectMembers ports teams.router.list_members.
func (s *Server) listProjectMembers(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	projectID, ok := pathProjectID(w, r)
	if !ok {
		return
	}
	if !s.projectGuard(w, r, user, &projectID, authz.ResourceProjects, authz.ActionView) {
		return
	}
	members, err := s.store.ProjectMembers(r.Context(), s.poolQuerier(), projectID)
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	rows := make([]memberResponse, 0, len(members))
	for _, member := range members {
		rows = append(rows, toMemberResponse(member))
	}
	writeJSON(w, http.StatusOK, rows)
}

// addProjectMember ports teams.router.add_member.
func (s *Server) addProjectMember(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	projectID, ok := pathProjectID(w, r)
	if !ok {
		return
	}
	var body struct {
		UserID *string `json:"user_id"`
		Role   *string `json:"role"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	problems := []fieldError{}
	if body.UserID == nil {
		problems = append(problems, missingField("body", "user_id"))
	} else if !uuidPattern.MatchString(*body.UserID) {
		problems = append(problems, uuidField(bodyLoc("user_id"), *body.UserID))
	}
	if body.Role != nil && !containsString(memberRoles, *body.Role) {
		problems = append(problems, enumField(bodyLoc("role"), *body.Role, memberRoles))
	}
	if len(problems) > 0 {
		writeFieldErrors(w, problems...)
		return
	}
	if !s.projectGuard(w, r, user, &projectID, authz.ResourceProjects, authz.ActionAdminister) {
		return
	}
	role := "member"
	if body.Role != nil {
		role = *body.Role
	}
	member, err := s.store.AddProjectMember(r.Context(), projectID, *body.UserID, role)
	switch {
	case errors.Is(err, store.ErrMemberExists):
		writeDetail(w, http.StatusConflict, "该用户已是项目成员", nil)
		return
	case err != nil:
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	writeJSON(w, http.StatusCreated, toMemberResponse(member))
}

// updateProjectMember ports teams.router.update_member_role.
func (s *Server) updateProjectMember(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	projectID, ok := pathProjectID(w, r)
	if !ok {
		return
	}
	memberUserID := r.PathValue("userID")
	if !uuidPattern.MatchString(memberUserID) {
		writeFieldErrors(w, uuidField(pathLoc("user_id"), memberUserID))
		return
	}
	var body struct {
		Role *string `json:"role"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if body.Role == nil {
		writeFieldErrors(w, missingField("body", "role"))
		return
	}
	if !containsString(memberRoles, *body.Role) {
		writeFieldErrors(w, enumField(bodyLoc("role"), *body.Role, memberRoles))
		return
	}
	if !s.projectGuard(w, r, user, &projectID, authz.ResourceProjects, authz.ActionAdminister) {
		return
	}
	member, err := s.store.UpdateProjectMemberRole(r.Context(), projectID, memberUserID, *body.Role)
	switch {
	case errors.Is(err, store.ErrMemberNotFound):
		writeDetail(w, http.StatusNotFound, "成员不存在", nil)
		return
	case err != nil:
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	writeJSON(w, http.StatusOK, toMemberResponse(member))
}

// removeProjectMember ports teams.router.remove_member.
func (s *Server) removeProjectMember(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	projectID, ok := pathProjectID(w, r)
	if !ok {
		return
	}
	memberUserID := r.PathValue("userID")
	if !uuidPattern.MatchString(memberUserID) {
		writeFieldErrors(w, uuidField(pathLoc("user_id"), memberUserID))
		return
	}
	if !s.projectGuard(w, r, user, &projectID, authz.ResourceProjects, authz.ActionAdminister) {
		return
	}
	err := s.store.RemoveProjectMember(r.Context(), projectID, memberUserID)
	switch {
	case errors.Is(err, store.ErrMemberNotFound):
		writeDetail(w, http.StatusNotFound, "成员不存在", nil)
		return
	case err != nil:
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	// The reference answers 204 with a JSON content type.
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusNoContent)
}

// listProjectUsers ports teams.router.list_users.
func (s *Server) listProjectUsers(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	projectID, ok := queryProjectID(w, r)
	if !ok {
		return
	}
	if !s.projectGuard(w, r, user, projectID, authz.ResourceProjects, authz.ActionView) {
		return
	}
	users, err := s.store.ProjectUsers(r.Context(), s.poolQuerier(), *projectID)
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	rows := make([]projectUserResponse, 0, len(users))
	for _, item := range users {
		rows = append(rows, toProjectUserResponse(item))
	}
	writeJSON(w, http.StatusOK, rows)
}

// listCandidateUsers ports teams.router.list_available_users.
func (s *Server) listCandidateUsers(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	projectID, ok := queryProjectID(w, r)
	if !ok {
		return
	}
	limit, problem := readQueryInt(r, "limit", 50, 1, 200)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	offset, problem := readQueryInt(r, "offset", 0, 0, 1<<30)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	if !s.projectGuard(w, r, user, projectID, authz.ResourceProjects, authz.ActionAdminister) {
		return
	}
	users, err := s.store.AvailableUsers(r.Context(), s.poolQuerier(), store.AvailableUserQuery{
		ProjectID: *projectID,
		Search:    r.URL.Query().Get("q"),
		Limit:     limit,
		Offset:    offset,
	})
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	rows := make([]projectUserResponse, 0, len(users))
	for _, item := range users {
		rows = append(rows, toProjectUserResponse(item))
	}
	writeJSON(w, http.StatusOK, rows)
}
