package api

import (
	"errors"
	"github.com/woyin/RDTools/backend-go/internal/security"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"net/http"
	"strings"
	"unicode/utf8"
)

// registerUser validates the payload and checks whether public registration is enabled before creating the account.
func (s *Server) registerUser(w http.ResponseWriter, r *http.Request) {
	raw, err := decodeRawObject(readBody(r))
	if err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	problems := []fieldError{}
	values := map[string]string{}
	for _, name := range []string{"username", "email", "password"} {
		value, present := raw[name]
		if !present {
			problems = append(problems, missingField("body", name))
			continue
		}
		if isNull(value) {
			problems = append(problems, fieldError{Type: "string_type", Loc: bodyLoc(name), Msg: "Input should be a valid string"})
			continue
		}
		text, err := stringValue(value)
		if err != nil {
			problems = append(problems, fieldError{Type: "string_type", Loc: bodyLoc(name), Msg: "Input should be a valid string"})
			continue
		}
		values[name] = text
	}
	if username, present := values["username"]; present {
		if utf8.RuneCountInString(username) < 3 {
			problems = append(problems, invalidValue(bodyLoc("username"), nil, "用户名至少需要3个字符"))
		}
		if utf8.RuneCountInString(username) > 50 {
			problems = append(problems, invalidValue(bodyLoc("username"), nil, "用户名不能超过50个字符"))
		}
	}
	if email, present := values["email"]; present {
		normalized, ok := normalizeEmail(email)
		if !ok {
			problems = append(problems, invalidValue(bodyLoc("email"), nil, "value is not a valid email address"))
		} else {
			values["email"] = normalized
		}
	}
	var fullName *string
	if value, present := raw["full_name"]; present {
		fullName, err = optionalString(value)
		if err != nil {
			problems = append(problems, fieldError{Type: "string_type", Loc: bodyLoc("full_name"), Msg: "Input should be a valid string"})
		}
	}
	if value, present := raw["role"]; present {
		role, err := stringValue(value)
		if err != nil || !containsString([]string{"admin", "manager", "developer", "tester"}, role) {
			problems = append(problems, enumField(bodyLoc("role"), string(value), []string{"admin", "manager", "developer", "tester"}))
		}
	}
	if len(problems) > 0 {
		writeFieldErrors(w, problems...)
		return
	}
	if !s.cfg.AllowRegistration {
		writeDetail(w, 403, "公开注册已关闭，请联系管理员创建账户", nil)
		return
	}
	// Duplicate detection precedes password policy in the Python contract.
	exists, err := s.store.UserIdentityExists(r.Context(), values["username"], values["email"])
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if exists {
		writeDetail(w, 409, "用户名或邮箱已存在", nil)
		return
	}
	if errors := security.ValidatePassword(values["password"]); len(errors) > 0 {
		writeDetail(w, 422, strings.Join(errors, "；"), nil)
		return
	}
	hash, err := security.HashPassword(values["password"])
	if err != nil {
		writeDetail(w, 500, "无法创建账户", nil)
		return
	}
	user, err := s.store.RegisterUser(r.Context(), values["username"], values["email"], hash, fullName)
	if errors.Is(err, store.ErrUserDuplicate) {
		writeDetail(w, 409, "用户名或邮箱已存在", nil)
		return
	}
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 201, toUserResponse(user))
}
