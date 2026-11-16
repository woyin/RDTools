package api

import (
	"encoding/json"
	"errors"
	"net/http"
	"strconv"
	"strings"
	"unicode/utf8"

	"github.com/woyin/RDTools/backend-go/internal/security"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// Administrator-managed user lifecycle endpoints. The reference is
// app/admin_users/router.py.
var (
	userRoles = []string{"admin", "manager", "developer", "tester"}
)

// requireUser resolves the caller, writing the reference's 401/403 when the
// token cannot be used.
func (s *Server) requireUser(w http.ResponseWriter, r *http.Request) (store.User, bool) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return store.User{}, false
	}
	return user, true
}

// requireAdmin is the global-administrator guard of the admin module.
func (s *Server) requireAdmin(w http.ResponseWriter, r *http.Request) (store.User, bool) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return store.User{}, false
	}
	if user.Role != "admin" {
		writeDetail(w, http.StatusForbidden, "仅系统管理员可管理用户", nil)
		return store.User{}, false
	}
	return user, true
}

// queryInt reads an integer query parameter, reporting the same 422 shapes as
// FastAPI's Query(ge, le) constraints.
func readQueryInt(r *http.Request, name string, def, min, max int) (int, *fieldError) {
	values, present := r.URL.Query()[name]
	if !present {
		return def, nil
	}
	raw := values[0]
	value, err := strconv.Atoi(raw)
	if err != nil {
		problem := intField(queryLoc(name), raw)
		return 0, &problem
	}
	if value < min {
		problem := greaterEqual(queryLoc(name), value, min)
		return 0, &problem
	}
	if value > max {
		problem := lessEqual(queryLoc(name), value, max)
		return 0, &problem
	}
	return value, nil
}

// readQueryBool reads a boolean query parameter the way Pydantic does.
func readQueryBool(r *http.Request, name string, def bool) (bool, *fieldError) {
	values, present := r.URL.Query()[name]
	if !present {
		return def, nil
	}
	raw := values[0]
	switch strings.ToLower(raw) {
	case "1", "true", "t", "yes", "y", "on":
		return true, nil
	case "0", "false", "f", "no", "n", "off":
		return false, nil
	}
	problem := fieldError{
		Type:  "bool_parsing",
		Loc:   queryLoc(name),
		Msg:   "Input should be a valid boolean, unable to interpret input",
		Input: raw,
	}
	return false, &problem
}

// listAdminUsers ports admin_users.router.list_users.
func (s *Server) listAdminUsers(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireAdmin(w, r); !ok {
		return
	}
	includeInactive, problem := readQueryBool(r, "include_inactive", false)
	if problem != nil {
		writeFieldErrors(w, *problem)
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
	users, err := s.store.ListUsers(r.Context(), s.poolQuerier(), store.ListUsersQuery{
		IncludeInactive: includeInactive,
		Search:          r.URL.Query().Get("q"),
		Limit:           limit,
		Offset:          offset,
	})
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	rows := make([]userResponse, 0, len(users))
	for _, user := range users {
		rows = append(rows, toUserResponse(user))
	}
	writeJSON(w, http.StatusOK, rows)
}

// createUserBody mirrors AdminUserCreate, with pointers so a missing field is
// distinguishable from a zero value.
type createUserBody struct {
	Username           *string `json:"username"`
	Email              *string `json:"email"`
	Password           *string `json:"password"`
	FullName           *string `json:"full_name"`
	Role               *string `json:"role"`
	MustChangePassword *bool   `json:"must_change_password"`
}

// createAdminUser ports admin_users.router.create_user.
func (s *Server) createAdminUser(w http.ResponseWriter, r *http.Request) {
	actor, ok := s.requireAdmin(w, r)
	if !ok {
		return
	}
	var body createUserBody
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	problems := []fieldError{}
	if body.Username == nil {
		problems = append(problems, missingField("body", "username"))
	} else if length := utf8.RuneCountInString(*body.Username); length < 3 {
		problems = append(problems, invalidValue(bodyLoc("username"), *body.Username, "用户名至少需要3个字符"))
	} else if length > 50 {
		problems = append(problems, invalidValue(bodyLoc("username"), *body.Username, "用户名不能超过50个字符"))
	}
	email := ""
	if body.Email == nil {
		problems = append(problems, missingField("body", "email"))
	} else if normalized, ok := normalizeEmail(*body.Email); !ok {
		problems = append(problems, invalidValue(bodyLoc("email"), *body.Email,
			"value is not a valid email address: An email address must have an @-sign."))
	} else {
		email = normalized
	}
	if body.Password == nil {
		problems = append(problems, missingField("body", "password"))
	}
	if body.Role != nil && !containsString(userRoles, *body.Role) {
		problems = append(problems, enumField(bodyLoc("role"), *body.Role, userRoles))
	}
	if len(problems) > 0 {
		writeFieldErrors(w, problems...)
		return
	}

	role := "developer"
	if body.Role != nil {
		role = *body.Role
	}
	mustChange := true
	if body.MustChangePassword != nil {
		mustChange = *body.MustChangePassword
	}
	if errors := security.ValidatePassword(*body.Password); len(errors) > 0 {
		writeDetail(w, http.StatusUnprocessableEntity, strings.Join(errors, "；"), nil)
		return
	}
	hashed, err := security.HashPassword(*body.Password)
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "无法创建访问令牌", nil)
		return
	}
	user, err := s.store.CreateUser(r.Context(), store.NewUser{
		Username:           *body.Username,
		Email:              email,
		FullName:           body.FullName,
		Role:               role,
		HashedPassword:     hashed,
		MustChangePassword: mustChange,
		ActorID:            actor.ID,
	})
	switch {
	case errors.Is(err, store.ErrUserDuplicate):
		writeDetail(w, http.StatusConflict, "用户名或邮箱已存在", nil)
		return
	case err != nil:
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	writeJSON(w, http.StatusCreated, toUserResponse(user))
}

// updateUserBody mirrors AdminUserUpdate: every field is optional.
type updateUserBody struct {
	FullName *string `json:"full_name"`
	Role     *string `json:"role"`
	IsActive *bool   `json:"is_active"`
	// fields records which keys the body carried, so an explicit null clears a
	// nullable column while a missing key leaves it untouched.
	fields map[string]json.RawMessage
}

// updateAdminUser ports admin_users.router.update_user.
func (s *Server) updateAdminUser(w http.ResponseWriter, r *http.Request) {
	actor, ok := s.requireAdmin(w, r)
	if !ok {
		return
	}
	userID := r.PathValue("userID")
	if !uuidPattern.MatchString(userID) {
		writeFieldErrors(w, uuidField(pathLoc("user_id"), userID))
		return
	}
	var body updateUserBody
	raw := readBody(r)
	body.fields = map[string]json.RawMessage{}
	if err := json.Unmarshal(raw, &body.fields); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if err := json.Unmarshal(raw, &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if body.Role != nil && !containsString(userRoles, *body.Role) {
		writeFieldErrors(w, enumField(bodyLoc("role"), *body.Role, userRoles))
		return
	}
	_, setFullName := body.fields["full_name"]
	user, err := s.store.UpdateUser(r.Context(), userID, store.UserUpdate{
		SetFullName: setFullName,
		FullName:    body.FullName,
		Role:        body.Role,
		IsActive:    body.IsActive,
		ActorID:     actor.ID,
		ActorIsUser: userID == actor.ID,
	})
	switch {
	case errors.Is(err, store.ErrNotFound):
		writeDetail(w, http.StatusNotFound, "用户不存在", nil)
		return
	case errors.Is(err, store.ErrAdminSelfLockout):
		writeDetail(w, http.StatusConflict, "不能禁用或降级当前管理员账户", nil)
		return
	case errors.Is(err, store.ErrLastActiveAdmin):
		writeDetail(w, http.StatusConflict, "不能禁用或降级最后一个管理员", nil)
		return
	case err != nil:
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	writeJSON(w, http.StatusOK, toUserResponse(user))
}

// resetAdminUserPassword ports admin_users.router.reset_password.
func (s *Server) resetAdminUserPassword(w http.ResponseWriter, r *http.Request) {
	actor, ok := s.requireAdmin(w, r)
	if !ok {
		return
	}
	userID := r.PathValue("userID")
	if !uuidPattern.MatchString(userID) {
		writeFieldErrors(w, uuidField(pathLoc("user_id"), userID))
		return
	}
	var body struct {
		NewPassword *string `json:"new_password"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if body.NewPassword == nil {
		writeFieldErrors(w, missingField("body", "new_password"))
		return
	}
	if problems := security.ValidatePassword(*body.NewPassword); len(problems) > 0 {
		writeDetail(w, http.StatusUnprocessableEntity, strings.Join(problems, "；"), nil)
		return
	}
	hashed, err := security.HashPassword(*body.NewPassword)
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "无法创建访问令牌", nil)
		return
	}
	err = s.store.ResetUserPassword(r.Context(), userID, hashed, actor.ID)
	switch {
	case errors.Is(err, store.ErrNotFound):
		writeDetail(w, http.StatusNotFound, "用户不存在", nil)
		return
	case err != nil:
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	// The reference answers 204 with a JSON content type.
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusNoContent)
}

