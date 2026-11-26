package api

import (
	"encoding/base64"
	"encoding/json"
	"github.com/skip2/go-qrcode"
	"github.com/woyin/RDTools/backend-go/internal/security"
	"net/http"
	"time"
)

// RegisterMFARoutes registers /api/v1/auth/mfa login challenge verification and authenticated factor management.
func (s *Server) RegisterMFARoutes(mux *http.ServeMux) {
	mux.HandleFunc("POST /api/v1/auth/mfa/verify", s.verifyMFALogin)
	mux.HandleFunc("GET /api/v1/auth/mfa/status", s.mfaStatus)
	mux.HandleFunc("POST /api/v1/auth/mfa/setup", s.setupMFA)
	mux.HandleFunc("POST /api/v1/auth/mfa/enable", s.enableMFA)
	mux.HandleFunc("POST /api/v1/auth/mfa/disable", s.disableMFA)
}

type mfaBody struct {
	Code         string
	PendingToken *string
	Secret       *string
}

func readMFABody(w http.ResponseWriter, r *http.Request) (mfaBody, bool) {
	raw, err := decodeRawObject(readBody(r))
	if err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return mfaBody{}, false
	}
	body := mfaBody{}
	if _, present := raw["code"]; !present {
		writeFieldErrors(w, missingField("body", "code"))
		return body, false
	}
	for _, entry := range []struct {
		name   string
		target **string
	}{{"pending_token", &body.PendingToken}, {"secret", &body.Secret}} {
		if value, present := raw[entry.name]; present {
			parsed, err := optionalString(value)
			if err != nil {
				writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc(entry.name), Msg: "Input should be a valid string"})
				return body, false
			}
			*entry.target = parsed
		}
	}
	if isNull(raw["code"]) || json.Unmarshal(raw["code"], &body.Code) != nil {
		writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc("code"), Msg: "Input should be a valid string"})
		return body, false
	}
	return body, true
}
func (s *Server) mfaToken(w http.ResponseWriter, id string, epoch int, verified bool) {
	token, err := security.IssueToken(s.cfg.JWTSecret, id, epoch, s.cfg.JWTExpireMin)
	if err != nil {
		writeDetail(w, 500, "无法创建访问令牌", nil)
		return
	}
	if verified {
		writeJSON(w, 200, map[string]any{"access_token": token, "token_type": "bearer", "mfa_verified": true})
	} else {
		writeJSON(w, 200, tokenResponse{AccessToken: token, TokenType: "bearer"})
	}
}
func (s *Server) verifyMFALogin(w http.ResponseWriter, r *http.Request) {
	body, ok := readMFABody(w, r)
	if !ok {
		return
	}
	if body.PendingToken == nil || *body.PendingToken == "" {
		writeDetail(w, 400, "缺少 pending_token", nil)
		return
	}
	id, err := security.ParsePendingToken(s.cfg.JWTSecret, *body.PendingToken)
	if err != nil {
		writeDetail(w, 401, "MFA 验证令牌已过期，请重新登录", nil)
		return
	}
	if !uuidPattern.MatchString(id) {
		writeDetail(w, 400, "无效的用户 ID", nil)
		return
	}
	user, err := s.store.UserByID(r.Context(), id)
	if err != nil || user.MFASecret == nil || *user.MFASecret == "" {
		writeDetail(w, 401, "用户未启用 MFA", nil)
		return
	}
	if !security.VerifyTOTP(*user.MFASecret, body.Code, time.Now()) {
		writeDetail(w, 401, "MFA 验证码错误", nil)
		return
	}
	s.mfaToken(w, user.ID, user.AuthEpoch, true)
}
func (s *Server) mfaStatus(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	writeJSON(w, 200, map[string]bool{"mfa_enabled": user.MFAEnabled, "mfa_available": true})
}
func (s *Server) setupMFA(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	if user.MFAEnabled {
		writeDetail(w, 409, "MFA 已经启用，如需重新配置请先禁用", nil)
		return
	}
	secret, err := security.GenerateMFASecret()
	if err != nil {
		writeDetail(w, 500, "无法生成 MFA secret", nil)
		return
	}
	uri := security.TOTPURI(secret, user.Username)
	image, err := qrcode.Encode(uri, qrcode.Medium, 256)
	if err != nil {
		writeDetail(w, 500, "无法生成 MFA QR code", nil)
		return
	}
	writeJSON(w, 200, map[string]string{"secret": secret, "uri": uri, "qr_code_data_uri": "data:image/png;base64," + base64.StdEncoding.EncodeToString(image)})
}
func (s *Server) enableMFA(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	body, ok := readMFABody(w, r)
	if !ok {
		return
	}
	if body.Secret == nil || *body.Secret == "" {
		writeDetail(w, 400, "缺少 MFA secret，请先调用 /mfa/setup", nil)
		return
	}
	if user.MFAEnabled {
		writeDetail(w, 409, "MFA 已经启用", nil)
		return
	}
	if !security.VerifyTOTP(*body.Secret, body.Code, time.Now()) {
		writeDetail(w, 401, "MFA 验证码错误，请确认认证器应用已正确配置", nil)
		return
	}
	updated, err := s.store.SetMFA(r.Context(), user.ID, true, body.Secret)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	s.mfaToken(w, updated.ID, updated.AuthEpoch, true)
}
func (s *Server) disableMFA(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	body, ok := readMFABody(w, r)
	if !ok {
		return
	}
	if !user.MFAEnabled {
		writeDetail(w, 409, "MFA 未启用", nil)
		return
	}
	if user.MFASecret == nil || !security.VerifyTOTP(*user.MFASecret, body.Code, time.Now()) {
		writeDetail(w, 401, "MFA 验证码错误", nil)
		return
	}
	updated, err := s.store.SetMFA(r.Context(), user.ID, false, nil)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	s.mfaToken(w, updated.ID, updated.AuthEpoch, false)
}
