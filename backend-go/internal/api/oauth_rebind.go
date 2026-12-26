package api

import (
	"encoding/json"
	"errors"
	"net/http"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// OAuth rebind (P07) lets an existing local account move to a new trusted
// OIDC identity, but only with two independent proofs:
//
//  1. the existing account holder is authenticated and pre-approves the exact
//     trusted issuer|sub, receiving a single-use, expiring confirmation code;
//  2. the new identity completes a full OIDC login (state + PKCE + nonce +
//     JWKS signature + email_verified) whose verified issuer|sub and email
//     match the confirmation.
//
// Neither an email claim alone nor an administrator can rebind or take over an
// account: there is no admin-only endpoint that writes external_id. Completion
// bumps auth_epoch (revoking every old session) and writes an audit row.
const (
	oauthRebindCodeField = "rebind_code"
	oauthRebindTTL       = 10 * time.Minute
	// oidcRebindCookie carries the single-use confirmation code from the
	// authenticated existing account into the new identity's browser OIDC
	// callback. It is HttpOnly and scoped to /api/v1/auth so the code never
	// appears in a URL, access log, Referer header or browser history.
	oidcRebindCookie = "rdtools_oidc_rebind"
)

// oauthRebindRequest is the body of the preview and confirmation endpoints.
type oauthRebindRequest struct {
	UserID   string `json:"user_id"`
	Provider string `json:"provider"`
	Subject  string `json:"subject"`
}

// validateOAuthRebindIdentity checks provider and subject against the
// configured trusted OIDC issuer. It returns the normalized provider/subject
// or a (status, detail) failure.
func (s *Server) validateOAuthRebindIdentity(provider, subject string) (string, string, int, string) {
	provider = strings.TrimSpace(provider)
	if provider == "" {
		provider = "oidc"
	}
	if provider != "oidc" {
		return "", "", http.StatusUnprocessableEntity, "仅支持 OIDC 身份重绑"
	}
	cfg := s.cfg.OAuth
	if cfg.OIDCIssuer == "" || cfg.OIDCClientID == "" || cfg.OIDCTokenURL == "" {
		return "", "", http.StatusNotImplemented, "OIDC 未配置"
	}
	subject = strings.TrimSpace(subject)
	issuer, sub, ok := strings.Cut(subject, "|")
	if !ok || strings.TrimSpace(issuer) == "" || strings.TrimSpace(sub) == "" {
		return "", "", http.StatusUnprocessableEntity, "身份标识必须为 issuer|sub"
	}
	if strings.TrimSpace(issuer) != cfg.OIDCIssuer {
		return "", "", http.StatusUnprocessableEntity, "身份签发方不受信任"
	}
	return provider, subject, 0, ""
}

// oauthRebindCode reads the single-use confirmation code from the POST form
// body only. The query string is never consulted, so the code cannot leak
// through URLs, access logs, Referer headers or browser history. Browser
// callbacks use the HttpOnly cookie instead (see oauthRebindCookieCode).
func oauthRebindCode(r *http.Request) string {
	if r.Method != http.MethodPost {
		return ""
	}
	_ = r.ParseForm()
	return strings.TrimSpace(r.PostForm.Get(oauthRebindCodeField))
}

// oauthRebindCookieCode reads the confirmation code from the dedicated HttpOnly
// cookie set when the existing account confirmed the rebind. It is the only
// channel the browser GET callback uses, so the code stays out of every URL.
func oauthRebindCookieCode(r *http.Request) string {
	cookie, err := r.Cookie(oidcRebindCookie)
	if err != nil {
		return ""
	}
	return strings.TrimSpace(cookie.Value)
}

// setOAuthRebindCookie issues the HttpOnly cookie that carries the confirmation
// code into the browser callback without ever putting it in a URL.
func (s *Server) setOAuthRebindCookie(w http.ResponseWriter, r *http.Request, code string, ttl time.Duration) {
	http.SetCookie(w, &http.Cookie{
		Name: oidcRebindCookie, Value: code, Path: "/api/v1/auth", HttpOnly: true,
		SameSite: http.SameSiteLaxMode, MaxAge: int(ttl.Seconds()), Secure: s.oidcCookieSecure(r),
	})
}

// clearOAuthRebindCookie removes the pending confirmation cookie after a
// callback (success or failure) so it cannot be replayed.
func (s *Server) clearOAuthRebindCookie(w http.ResponseWriter, r *http.Request) {
	http.SetCookie(w, &http.Cookie{
		Name: oidcRebindCookie, Value: "", Path: "/api/v1/auth", HttpOnly: true,
		SameSite: http.SameSiteLaxMode, MaxAge: -1, Secure: s.oidcCookieSecure(r),
	})
}

// previewOAuthRebind is the read-only dry-run: it lists the affected account,
// the binding that would change and any blocking reason, writing nothing.
func (s *Server) previewOAuthRebind(w http.ResponseWriter, r *http.Request) {
	actor, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	var body oauthRebindRequest
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	provider, subject, status, detail := s.validateOAuthRebindIdentity(body.Provider, body.Subject)
	if status != 0 {
		writeDetail(w, status, detail, nil)
		return
	}
	targetID := actor.ID
	if requested := strings.TrimSpace(body.UserID); requested != "" && requested != actor.ID {
		if actor.Role != "admin" {
			writeDetail(w, http.StatusForbidden, "仅管理员可预览其他账户的重绑", nil)
			return
		}
		if !uuidPattern.MatchString(requested) {
			writeFieldErrors(w, uuidField(bodyLoc("user_id"), requested))
			return
		}
		targetID = requested
	}
	preview, err := s.store.PreviewOAuthRebind(r.Context(), targetID, provider, subject)
	switch {
	case errors.Is(err, store.ErrNotFound):
		writeDetail(w, http.StatusNotFound, "用户不存在", nil)
		return
	case err != nil:
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	writeJSON(w, http.StatusOK, preview)
}

// createOAuthRebindConfirmation issues the single-use, expiring confirmation
// code for the authenticated existing account. The plaintext code is returned
// once; only its hash is stored. The caller then completes the new identity's
// OIDC login carrying that code.
func (s *Server) createOAuthRebindConfirmation(w http.ResponseWriter, r *http.Request) {
	actor, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	var body oauthRebindRequest
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	provider, subject, status, detail := s.validateOAuthRebindIdentity(body.Provider, body.Subject)
	if status != 0 {
		writeDetail(w, status, detail, nil)
		return
	}
	code, expiresAt, err := s.store.CreateOAuthRebindConfirmation(r.Context(), actor.ID, provider, subject, actor.Email, oauthRebindTTL)
	switch {
	case errors.Is(err, store.ErrOAuthRebindAlreadyBound):
		writeDetail(w, http.StatusConflict, "该身份已绑定当前账户", nil)
		return
	case errors.Is(err, store.ErrOAuthRebindIdentityTaken):
		writeDetail(w, http.StatusConflict, "该身份已绑定其他账户", nil)
		return
	case errors.Is(err, store.ErrNotFound):
		writeDetail(w, http.StatusUnauthorized, "无法验证凭据", nil)
		return
	case err != nil:
		var rule store.RuleError
		if errors.As(err, &rule) {
			writeDetail(w, rule.Status, rule.Detail, nil)
			return
		}
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	s.setOAuthRebindCookie(w, r, code, oauthRebindTTL)
	writeJSON(w, http.StatusCreated, map[string]any{
		"provider":            provider,
		"subject":             subject,
		"confirmation_code":   code,
		"expires_at":          expiresAt.UTC().Format(time.RFC3339),
		"expires_in_seconds":  int(expiresAt.Sub(time.Now()).Seconds()),
		"single_use":          true,
		"completion_endpoint": "/api/v1/auth/oauth/oidc/callback",
	})
}

// completeOAuthRebind consumes the confirmation code for an already verified
// OIDC identity. The verified issuer|sub and email must match the values the
// existing account pre-approved; on success the account is rebound, its old
// sessions are revoked and an audit row is written.
func (s *Server) completeOAuthRebind(w http.ResponseWriter, r *http.Request, provider oauthProvider, subject, email, code string) (store.User, bool) {
	code = strings.TrimSpace(code)
	if code == "" {
		writeDetail(w, http.StatusUnprocessableEntity, "缺少重绑确认码", nil)
		return store.User{}, false
	}
	if provider.Provider != "oidc" {
		writeDetail(w, http.StatusBadRequest, "仅 OIDC 支持身份重绑", nil)
		return store.User{}, false
	}
	userAgent := ""
	if ua := auditUserAgent(r); ua != nil {
		userAgent = *ua
	}
	user, err := s.store.ApplyOAuthRebind(r.Context(), store.OAuthRebindApply{
		CodeHash:  sha256Hex(code),
		Provider:  provider.Provider,
		Subject:   subject,
		Email:     email,
		IPAddress: auditClientIP(r),
		UserAgent: userAgent,
	})
	switch {
	case err == nil:
		return user, true
	case errors.Is(err, store.ErrOAuthRebindInvalid):
		writeDetail(w, http.StatusUnauthorized, "重绑确认码无效或已过期", nil)
	case errors.Is(err, store.ErrOAuthRebindSubjectMismatch):
		writeDetail(w, http.StatusForbidden, "已验证身份与确认的重绑身份不一致", nil)
	case errors.Is(err, store.ErrOAuthRebindEmailMismatch):
		writeDetail(w, http.StatusForbidden, "已验证邮箱与现有账户不一致", nil)
	case errors.Is(err, store.ErrOAuthRebindIdentityTaken):
		writeDetail(w, http.StatusConflict, "该身份已绑定其他账户", nil)
	default:
		s.writeWorkItemError(w, err)
	}
	return store.User{}, false
}
