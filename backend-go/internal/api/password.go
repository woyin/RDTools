package api

import (
	"encoding/json"
	"net/http"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/security"
)

// tokenResponse mirrors auth.schemas.TokenResponse.
type tokenResponse struct {
	AccessToken string `json:"access_token"`
	TokenType   string `json:"token_type"`
}

// passwordHistory renders the last five hashes the reference keeps.
func passwordHistory(previous *string, newHash string) string {
	history := []string{}
	if previous != nil && *previous != "" {
		if err := json.Unmarshal([]byte(*previous), &history); err != nil {
			history = []string{}
		}
	}
	history = append(history, newHash)
	if len(history) > 5 {
		history = history[len(history)-5:]
	}
	encoded, _ := json.Marshal(history)
	return string(encoded)
}

// passwordReused reports whether the new password matches any stored hash.
func passwordReused(password string, previous *string) bool {
	if previous == nil || *previous == "" {
		return false
	}
	var history []string
	if err := json.Unmarshal([]byte(*previous), &history); err != nil {
		return false
	}
	for _, hash := range history {
		if security.VerifyPassword(password, hash) {
			return true
		}
	}
	return false
}

// changePassword ports auth.router.change_password: PUT /auth/password with the
// two passwords as query parameters, matching the reference signature.
func (s *Server) changePassword(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	query := r.URL.Query()
	problems := []fieldError{}
	for _, name := range []string{"current_password", "new_password"} {
		if _, present := query[name]; !present {
			problems = append(problems, missingField("query", name))
		}
	}
	if len(problems) > 0 {
		writeFieldErrors(w, problems...)
		return
	}
	current := query.Get("current_password")
	newPassword := query.Get("new_password")

	if user.HashedPassword == nil {
		writeDetail(w, http.StatusBadRequest, "当前用户未设置密码（通过 OAuth 登录）", nil)
		return
	}
	if !security.VerifyPassword(current, *user.HashedPassword) {
		writeDetail(w, http.StatusUnauthorized, "当前密码错误", nil)
		return
	}
	if violations := security.ValidatePassword(newPassword); len(violations) > 0 {
		writeDetail(w, http.StatusUnprocessableEntity, strings.Join(violations, "；"), nil)
		return
	}
	if passwordReused(newPassword, user.PasswordHistory) {
		writeDetail(w, http.StatusUnprocessableEntity, "新密码不能与最近使用过的密码相同", nil)
		return
	}

	hashed, err := security.HashPassword(newPassword)
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "无法创建访问令牌", nil)
		return
	}
	epoch, err := s.store.ChangePassword(r.Context(), user.ID, hashed, passwordHistory(user.PasswordHistory, hashed))
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	token, err := security.IssueToken(s.cfg.JWTSecret, user.ID, epoch, s.cfg.JWTExpireMin)
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "无法创建访问令牌", nil)
		return
	}
	writeJSON(w, http.StatusOK, tokenResponse{AccessToken: token, TokenType: "bearer"})
}
