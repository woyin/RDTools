package api

import (
	"encoding/json"
	"errors"
	"net/http"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/security"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// principal builds the authz principal for an authenticated user.
func principal(user store.User) authz.Principal {
	return authz.Principal{UserID: user.ID, IsAdmin: user.Role == "admin"}
}

type loginRequest struct {
	Username string `json:"username"`
	Password string `json:"password"`
}

type loginResponse struct {
	AccessToken        *string `json:"access_token"`
	TokenType          string  `json:"token_type"`
	MFARequired        bool    `json:"mfa_required"`
	MustChangePassword bool    `json:"must_change_password"`
	PendingToken       *string `json:"pending_token"`
}

type userResponse struct {
	ID                 string  `json:"id"`
	Username           string  `json:"username"`
	Email              string  `json:"email"`
	FullName           *string `json:"full_name"`
	IsActive           bool    `json:"is_active"`
	Role               string  `json:"role"`
	ExternalID         *string `json:"external_id"`
	MFAEnabled         bool    `json:"mfa_enabled"`
	MustChangePassword bool    `json:"must_change_password"`
	CreatedAt          string  `json:"created_at"`
	UpdatedAt          string  `json:"updated_at"`
}

// pythonDateTime renders a naive timestamp the way Python's datetime.isoformat
// does: microseconds only when they are non-zero.
func pythonDateTime(value time.Time) string {
	if value.Nanosecond() == 0 {
		return value.Format("2006-01-02T15:04:05")
	}
	return value.Format("2006-01-02T15:04:05.000000")
}

func toUserResponse(user store.User) userResponse {
	return userResponse{
		ID:                 user.ID,
		Username:           user.Username,
		Email:              user.Email,
		FullName:           user.FullName,
		IsActive:           user.IsActive,
		Role:               user.Role,
		ExternalID:         user.ExternalID,
		MFAEnabled:         user.MFAEnabled,
		MustChangePassword: user.MustChangePassword,
		CreatedAt:          pythonDateTime(user.CreatedAt),
		UpdatedAt:          pythonDateTime(user.UpdatedAt),
	}
}

func (s *Server) login(w http.ResponseWriter, r *http.Request) {
	var request loginRequest
	if err := json.NewDecoder(r.Body).Decode(&request); err != nil {
		writeJSON(w, http.StatusUnprocessableEntity, map[string]any{"detail": []any{}})
		return
	}
	user, err := s.store.UserByUsername(r.Context(), request.Username)
	if errors.Is(err, store.ErrNotFound) {
		writeDetail(w, http.StatusUnauthorized, "用户名或密码错误", nil)
		return
	}
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	if user.UserKind == "agent" || user.HashedPassword == nil {
		writeDetail(w, http.StatusUnauthorized, "用户名或密码错误", nil)
		return
	}
	if !security.VerifyPassword(request.Password, *user.HashedPassword) {
		writeDetail(w, http.StatusUnauthorized, "用户名或密码错误", nil)
		return
	}
	if !user.IsActive {
		writeDetail(w, http.StatusForbidden, "用户已被禁用", nil)
		return
	}
	if user.MFAEnabled && user.MFASecret != nil && *user.MFASecret != "" {
		pending, err := security.IssuePendingToken(s.cfg.JWTSecret, user.ID)
		if err != nil {
			writeDetail(w, 500, "无法创建访问令牌", nil)
			return
		}
		writeJSON(w, http.StatusOK, loginResponse{MFARequired: true, TokenType: "bearer", PendingToken: &pending})
		return
	}
	token, err := security.IssueToken(s.cfg.JWTSecret, user.ID, user.AuthEpoch, s.cfg.JWTExpireMin)
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "无法创建访问令牌", nil)
		return
	}
	writeJSON(w, http.StatusOK, loginResponse{
		AccessToken:        &token,
		TokenType:          "bearer",
		MustChangePassword: user.MustChangePassword,
	})
}

// currentUser resolves the bearer token (or ?token=) into a user row, matching
// the Python dependency's status codes and messages.
func (s *Server) currentUser(r *http.Request) (store.User, *authFailure) {
	token := ""
	if scheme, value, present := strings.Cut(r.Header.Get("Authorization"), " "); present && strings.EqualFold(scheme, "bearer") {
		token = value
	}
	if token == "" {
		token = r.URL.Query().Get("token")
	}
	if token == "" {
		return store.User{}, &authFailure{status: http.StatusUnauthorized, detail: "无法验证凭据"}
	}
	claims, err := security.ParseToken(s.cfg.JWTSecret, token)
	if err != nil {
		return store.User{}, &authFailure{status: http.StatusUnauthorized, detail: "无法验证凭据"}
	}
	user, err := s.store.UserByID(r.Context(), claims.Sub)
	if err != nil || claims.Ver != user.AuthEpoch {
		return store.User{}, &authFailure{status: http.StatusUnauthorized, detail: "无法验证凭据"}
	}
	if !user.IsActive {
		return store.User{}, &authFailure{status: http.StatusForbidden, detail: "用户已被禁用"}
	}
	if user.MustChangePassword && !passwordChangeAllowed(r.URL.Path) {
		return store.User{}, &authFailure{status: http.StatusForbidden, detail: "必须先修改临时密码"}
	}
	return user, nil
}

type authFailure struct {
	status int
	detail string
}

// passwordChangeAllowed lists the only paths a forced-password user may reach.
func passwordChangeAllowed(path string) bool {
	switch path {
	case "/api/v1/auth/me", "/api/v1/auth/password":
		return true
	default:
		return false
	}
}

func (s *Server) me(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	writeJSON(w, http.StatusOK, toUserResponse(user))
}
