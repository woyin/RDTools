package api

import (
	"context"
	"crypto"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/sha512"
	"crypto/subtle"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math/big"
	"net/http"
	"net/netip"
	"net/url"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/outboundhttp"
	"github.com/woyin/RDTools/backend-go/internal/security"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// oauthHTTPClient builds the outbound client for OAuth token, profile and JWKS
// requests. It is a package variable so an OIDC test can point the flow at a
// local identity provider; production always uses the outbound network
// boundary, which refuses local and private addresses.
var oauthHTTPClient = outboundhttp.Client

// oidcStateCookie carries the one-time state back to the callback. The state is
// never repeated in a response body: only the authorization URL embeds it.
const (
	oidcStateCookie  = "rdtools_oidc_state"
	oidcStateTTL     = 10 * time.Minute
	oidcClockSkew    = 60 * time.Second
	oidcJWKSTTL      = 5 * time.Minute
	oidcHandoffTTL   = 60 * time.Second
	oidcHandoffField = "oidc_handoff"
	oidcLoginPage    = "/login"
)

// RegisterOAuthRoutes registers Microsoft, GitHub and OIDC login plus callbacks.
func (s *Server) RegisterOAuthRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/auth/microsoft/login", s.microsoftLogin)
	mux.HandleFunc("GET /api/v1/auth/microsoft/callback", s.oauthCallback)
	mux.HandleFunc("GET /api/v1/auth/oauth/github/callback", s.oauthCallback)
	mux.HandleFunc("POST /api/v1/auth/oauth/oidc/callback", s.oauthCallback)
	mux.HandleFunc("GET /api/v1/auth/oauth/oidc/callback", s.oauthCallback)
	mux.HandleFunc("GET /api/v1/auth/oidc/login", s.oidcLogin)
	mux.HandleFunc("POST /api/v1/auth/oidc/handoff", s.oidcHandoffExchange)
	mux.HandleFunc("POST /api/v1/auth/oauth/rebind/preview", s.previewOAuthRebind)
	mux.HandleFunc("POST /api/v1/auth/oauth/rebind/confirmations", s.createOAuthRebindConfirmation)
}

// oauthHTTPClientFor resolves the outbound client for one OAuth request. The
// loopback relaxation only applies when the explicit OIDCAllowLocalIDP test
// switch is on, so production still refuses local and private addresses.
func (s *Server) oauthHTTPClientFor(ctx context.Context, target string) (*http.Client, error) {
	if s.cfg.OAuth.OIDCAllowLocalIDP {
		if parsed, err := url.Parse(target); err == nil && isLoopbackHost(parsed.Hostname()) {
			return outboundhttp.LoopbackClient(10 * time.Second), nil
		}
	}
	return oauthHTTPClient(ctx, target)
}

// isLoopbackHost reports whether host names the local machine. It is only used
// behind the OIDCAllowLocalIDP test switch.
func isLoopbackHost(host string) bool {
	trimmed := strings.TrimRight(strings.ToLower(host), ".")
	if trimmed == "localhost" {
		return true
	}
	address, err := netip.ParseAddr(trimmed)
	return err == nil && address.IsLoopback()
}

func (s *Server) microsoftLogin(w http.ResponseWriter, r *http.Request) {
	cfg := s.cfg.OAuth
	target := "https://login.microsoftonline.com/" + cfg.MicrosoftTenantID + "/oauth2/v2.0/authorize?client_id=" + cfg.MicrosoftClientID + "&response_type=code&redirect_uri=" + cfg.MicrosoftRedirectURI + "&scope=openid+profile+email"
	writeJSON(w, 200, map[string]string{"auth_url": target, "message": "请访问 auth_url 进行 Microsoft 登录"})
}

// oauthFetch performs one outbound request through the server's OAuth client
// and returns the raw response body. A non-2xx answer is an error carrying the
// status.
func (s *Server) oauthFetch(ctx context.Context, target, method string, form url.Values, token string) ([]byte, error) {
	client, err := s.oauthHTTPClientFor(ctx, target)
	if err != nil {
		return nil, err
	}
	defer client.CloseIdleConnections()
	var body io.Reader
	if form != nil {
		body = strings.NewReader(form.Encode())
	}
	request, err := http.NewRequestWithContext(ctx, method, target, body)
	if err != nil {
		return nil, err
	}
	if form != nil {
		request.Header.Set("Content-Type", "application/x-www-form-urlencoded")
		request.Header.Set("Accept", "application/json")
	}
	if token != "" {
		request.Header.Set("Authorization", "Bearer "+token)
	}
	response, err := client.Do(request)
	if err != nil {
		return nil, err
	}
	defer response.Body.Close()
	if response.StatusCode < 200 || response.StatusCode >= 300 {
		return nil, fmt.Errorf("OAuth upstream status %d", response.StatusCode)
	}
	return io.ReadAll(io.LimitReader(response.Body, 1<<20))
}

func (s *Server) oauthJSON(ctx context.Context, target, method string, form url.Values, token string) (map[string]any, error) {
	raw, err := s.oauthFetch(ctx, target, method, form, token)
	if err != nil {
		return nil, err
	}
	var result map[string]any
	if err := json.Unmarshal(raw, &result); err != nil {
		return nil, err
	}
	return result, nil
}

// randomURLToken returns n random bytes encoded as unpadded base64url.
func randomURLToken(n int) (string, error) {
	buffer := make([]byte, n)
	if _, err := rand.Read(buffer); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(buffer), nil
}

func sha256Hex(value string) string {
	sum := sha256.Sum256([]byte(value))
	return hex.EncodeToString(sum[:])
}

// oidcLogin starts an OIDC authorization-code flow with PKCE (S256), a
// one-time state and a nonce. The state value is returned only in an HttpOnly
// cookie; the body carries the authorization URL alone.
func (s *Server) oidcLogin(w http.ResponseWriter, r *http.Request) {
	cfg := s.cfg.OAuth
	if cfg.OIDCClientID == "" || cfg.OIDCAuthorizeURL == "" || cfg.OIDCTokenURL == "" {
		writeDetail(w, http.StatusNotImplemented, "OIDC 未配置", nil)
		return
	}
	if org := strings.TrimSpace(cfg.OIDCOrganizationID); org != "" && !uuidPattern.MatchString(org) {
		writeDetail(w, http.StatusInternalServerError, "OIDC 组织配置无效", nil)
		return
	}
	state, err := randomURLToken(32)
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "无法创建登录状态", nil)
		return
	}
	nonce, err := randomURLToken(24)
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "无法创建登录状态", nil)
		return
	}
	verifier, err := randomURLToken(48)
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "无法创建登录状态", nil)
		return
	}
	challengeSum := sha256.Sum256([]byte(verifier))
	challenge := base64.RawURLEncoding.EncodeToString(challengeSum[:])
	redirect := strings.TrimSpace(cfg.OIDCRedirectURI)
	if redirect == "" {
		scheme := "http"
		if r.TLS != nil {
			scheme = "https"
		}
		redirect = scheme + "://" + r.Host + "/api/v1/auth/oauth/oidc/callback"
	}
	if err := s.store.CreateOIDCLoginState(r.Context(), "oidc", sha256Hex(state), nonce, verifier, redirect, oidcStateTTL); err != nil {
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	http.SetCookie(w, &http.Cookie{
		Name: oidcStateCookie, Value: state, Path: "/api/v1/auth", HttpOnly: true,
		SameSite: http.SameSiteLaxMode, MaxAge: int(oidcStateTTL.Seconds()), Secure: s.oidcCookieSecure(r),
	})
	scopes := strings.TrimSpace(cfg.OIDCScopes)
	if scopes == "" {
		scopes = "openid email profile"
	}
	query := url.Values{
		"response_type":         {"code"},
		"client_id":             {cfg.OIDCClientID},
		"redirect_uri":          {redirect},
		"scope":                 {scopes},
		"state":                 {state},
		"nonce":                 {nonce},
		"code_challenge":        {challenge},
		"code_challenge_method": {"S256"},
	}
	separator := "?"
	if strings.Contains(cfg.OIDCAuthorizeURL, "?") {
		separator = "&"
	}
	writeJSON(w, http.StatusOK, map[string]string{"auth_url": cfg.OIDCAuthorizeURL + separator + query.Encode()})
}

// oidcCallbackState reads the state from the query string (or the POST body)
// and requires the browser to present the matching state cookie. The comparison
// is constant time; a missing cookie or a mismatch reports false so a callback
// cannot complete a login started in another browser (login CSRF).
func oidcCallbackState(r *http.Request) (string, bool) {
	queryState := r.URL.Query().Get("state")
	if queryState == "" && r.Method == http.MethodPost {
		_ = r.ParseForm()
		queryState = r.PostForm.Get("state")
	}
	cookie, err := r.Cookie(oidcStateCookie)
	if err != nil || cookie.Value == "" || queryState == "" {
		return "", false
	}
	if subtle.ConstantTimeCompare([]byte(queryState), []byte(cookie.Value)) != 1 {
		return "", false
	}
	return queryState, true
}

// oidcCookieSecure decides the Secure attribute of the state cookie: TLS on the
// connection, the explicit OIDCCookieSecure switch, or an https trusted proxy
// header. Marking the cookie Secure is always safe, so an https proxy hint can
// only tighten it.
func (s *Server) oidcCookieSecure(r *http.Request) bool {
	if r.TLS != nil || s.cfg.OAuth.OIDCCookieSecure {
		return true
	}
	return strings.EqualFold(strings.TrimSpace(r.Header.Get("X-Forwarded-Proto")), "https")
}

// clearOIDCStateCookie expires the one-time state cookie after a callback.
func (s *Server) clearOIDCStateCookie(w http.ResponseWriter, r *http.Request) {
	http.SetCookie(w, &http.Cookie{
		Name: oidcStateCookie, Value: "", Path: "/api/v1/auth", HttpOnly: true,
		SameSite: http.SameSiteLaxMode, MaxAge: -1, Secure: s.oidcCookieSecure(r),
	})
}

// oauthProvider bundles the endpoints and credentials one callback path uses.
type oauthProvider struct {
	Provider, Label, TokenURL, ProfileURL, ClientID, ClientSecret, Redirect string
}

// oauthProviderFor resolves the callback path onto one provider. A non-empty
// detail means the provider is not configured and the caller answers 501.
func (s *Server) oauthProviderFor(path string) (oauthProvider, string) {
	cfg := s.cfg.OAuth
	switch {
	case strings.Contains(path, "/github/"):
		if cfg.GitHubClientID == "" {
			return oauthProvider{}, "GitHub OAuth 未配置"
		}
		return oauthProvider{"github", "GitHub", "https://github.com/login/oauth/access_token", "https://api.github.com/user", cfg.GitHubClientID, cfg.GitHubClientSecret, ""}, ""
	case strings.Contains(path, "/oidc/"):
		if cfg.OIDCClientID == "" || cfg.OIDCTokenURL == "" {
			return oauthProvider{}, "OIDC 未配置"
		}
		return oauthProvider{"oidc", "OIDC", cfg.OIDCTokenURL, cfg.OIDCProfileURL, cfg.OIDCClientID, cfg.OIDCClientSecret, ""}, ""
	default:
		return oauthProvider{"microsoft", "Microsoft", "https://login.microsoftonline.com/" + cfg.MicrosoftTenantID + "/oauth2/v2.0/token", "https://graph.microsoft.com/v1.0/me", cfg.MicrosoftClientID, cfg.MicrosoftClientSecret, cfg.MicrosoftRedirectURI}, ""
	}
}

// writeOAuthFailure renders a provider failure with the provider-specific prefix.
func writeOAuthFailure(w http.ResponseWriter, provider oauthProvider, err error) {
	prefix := provider.Label + " OAuth 失败: "
	if provider.Provider == "oidc" {
		prefix = "OIDC 认证失败: "
	}
	writeDetail(w, 502, prefix+err.Error(), nil)
}

// beginOIDCCallback consumes the one-time state of an OIDC callback and adopts
// the redirect URI recorded with it. It returns false after writing the error
// response when the state is missing, unknown, consumed or expired.
func (s *Server) beginOIDCCallback(w http.ResponseWriter, r *http.Request, provider *oauthProvider) (store.OIDCLoginState, bool) {
	if provider.Provider != "oidc" {
		return store.OIDCLoginState{}, true
	}
	rawState, bound := oidcCallbackState(r)
	if !bound {
		writeDetail(w, http.StatusUnauthorized, "缺少或无效的 OIDC state cookie", nil)
		return store.OIDCLoginState{}, false
	}
	state, err := s.store.ConsumeOIDCLoginState(r.Context(), "oidc", sha256Hex(rawState))
	if err != nil {
		if errors.Is(err, store.ErrOIDCStateInvalid) {
			writeDetail(w, http.StatusUnauthorized, "OIDC state 无效或已过期", nil)
			return store.OIDCLoginState{}, false
		}
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return store.OIDCLoginState{}, false
	}
	s.clearOIDCStateCookie(w, r)
	if state.RedirectURI != "" {
		provider.Redirect = state.RedirectURI
	}
	return state, true
}

// exchangeOAuthCode trades the authorization code for a token response,
// presenting the stored PKCE verifier on the OIDC path.
func (s *Server) exchangeOAuthCode(ctx context.Context, provider oauthProvider, code, verifier string) (map[string]any, error) {
	form := url.Values{
		"grant_type":    {"authorization_code"},
		"code":          {code},
		"redirect_uri":  {provider.Redirect},
		"client_id":     {provider.ClientID},
		"client_secret": {provider.ClientSecret},
	}
	if provider.Provider == "oidc" && verifier != "" {
		form.Set("code_verifier", verifier)
	}
	return s.oauthJSON(ctx, provider.TokenURL, "POST", form, "")
}

// errOIDCEmailUnverified marks an OIDC id_token whose email claim is not
// verified; the callback answers 403 and creates no account.
var errOIDCEmailUnverified = errors.New("OIDC 邮箱未验证")

// resolveOAuthIdentity verifies the OIDC id_token and, when the provider is
// Microsoft/GitHub, loads the profile endpoint. An OIDC id_token must carry a
// trusted subject, an email and email_verified=true; the profile endpoint is
// never consulted to bypass those checks.
func (s *Server) resolveOAuthIdentity(ctx context.Context, provider oauthProvider, tokenResponse map[string]any, nonce string) (map[string]any, map[string]any, error) {
	var claims map[string]any
	if provider.Provider == "oidc" {
		verified, err := s.verifyOIDCIDToken(ctx, tokenResponse, nonce)
		if err != nil {
			return nil, nil, err
		}
		claims = verified
		if claimString(claims, "sub") == "" {
			return nil, nil, fmt.Errorf("id_token 缺少 sub")
		}
		if claimString(claims, "email") == "" {
			return nil, nil, fmt.Errorf("id_token 缺少邮箱")
		}
		if flag, ok := claims["email_verified"].(bool); !ok || !flag {
			return nil, nil, errOIDCEmailUnverified
		}
		return claims, map[string]any{}, nil
	}
	token, ok := tokenResponse["access_token"].(string)
	if !ok {
		return nil, nil, fmt.Errorf("access_token missing")
	}
	profile, err := s.oauthJSON(ctx, provider.ProfileURL, "GET", nil, token)
	if err != nil {
		return nil, nil, err
	}
	return claims, profile, nil
}

// oauthIdentityFields maps provider claims and profile onto the local email,
// username and trusted external subject the account is bound to. For OIDC the
// subject is the verified issuer joined with the sub claim, so a binding is
// scoped to one issuer and cannot be replayed by another IdP.
func oauthIdentityFields(provider string, claims, profile map[string]any) (email, username, subject string) {
	text := func(key string) string { value, _ := profile[key].(string); return value }
	profileID := func() string {
		switch value := profile["id"].(type) {
		case string:
			return value
		case float64:
			return strconv.FormatFloat(value, 'f', -1, 64)
		}
		return text("node_id")
	}
	switch provider {
	case "microsoft":
		email = text("mail")
		if email == "" {
			email = text("userPrincipalName")
		}
		username = text("displayName")
		if _, exists := profile["displayName"]; !exists {
			username = strings.Split(email, "@")[0]
		}
		subject = profileID()
	case "github":
		username = text("login")
		if _, exists := profile["login"]; !exists {
			username = "github_user"
		}
		email = text("email")
		if email == "" {
			fallback := text("login")
			if _, exists := profile["login"]; !exists {
				fallback = "user"
			}
			email = fallback + "@github.oauth"
		}
		subject = profileID()
	case "oidc":
		email = claimString(claims, "email")
		for _, candidate := range []string{
			claimString(claims, "name"), claimString(claims, "preferred_username"),
			text("name"), text("preferred_username"),
		} {
			if username == "" {
				username = candidate
			}
		}
		if username == "" {
			username = strings.Split(email, "@")[0]
		}
		if sub := claimString(claims, "sub"); sub != "" {
			subject = claimString(claims, "iss") + "|" + sub
		}
	}
	return email, username, subject
}

// oauthCallbackCode reads the authorization code from the query string or, for
// a POST callback, the form body. Reading the body lets a programmatic caller
// present a rebind confirmation without ever placing it in a URL.
func oauthCallbackCode(r *http.Request) string {
	code := strings.TrimSpace(r.URL.Query().Get("code"))
	if code == "" && r.Method == http.MethodPost {
		_ = r.ParseForm()
		code = strings.TrimSpace(r.PostForm.Get("code"))
	}
	return code
}

// oauthCallback reads provider-specific callback input before exchanging it for a local authentication response.
func (s *Server) oauthCallback(w http.ResponseWriter, r *http.Request) {
	authCode := oauthCallbackCode(r)
	if authCode == "" {
		writeFieldErrors(w, missingField("query", "code"))
		return
	}
	provider, missing := s.oauthProviderFor(r.URL.Path)
	if missing != "" {
		writeDetail(w, 501, missing, nil)
		return
	}
	oidcState, ok := s.beginOIDCCallback(w, r, &provider)
	if !ok {
		return
	}
	tokenResponse, err := s.exchangeOAuthCode(r.Context(), provider, authCode, oidcState.CodeVerifier)
	if err != nil {
		writeOAuthFailure(w, provider, err)
		return
	}
	claims, profile, err := s.resolveOAuthIdentity(r.Context(), provider, tokenResponse, oidcState.Nonce)
	if err != nil {
		if errors.Is(err, errOIDCEmailUnverified) {
			writeDetail(w, http.StatusForbidden, "OIDC 邮箱未验证", nil)
			return
		}
		writeOAuthFailure(w, provider, err)
		return
	}
	email, username, subject := oauthIdentityFields(provider.Provider, claims, profile)
	if email == "" {
		writeDetail(w, 400, "无法获取 "+provider.Label+" 账户邮箱", nil)
		return
	}
	if subject == "" {
		writeDetail(w, 400, "无法获取 "+provider.Label+" 外部身份标识", nil)
		return
	}
	organizationID := ""
	if provider.Provider == "oidc" {
		organizationID = strings.TrimSpace(s.cfg.OAuth.OIDCOrganizationID)
		if organizationID != "" && !uuidPattern.MatchString(organizationID) {
			writeDetail(w, http.StatusInternalServerError, "OIDC 组织配置无效", nil)
			return
		}
	}
	// A rebind confirmation is read from the HttpOnly cookie (browser flow) or
	// the POST body (programmatic flow), never from the query string, so the
	// one-time code cannot leak through URLs, access logs or Referer headers.
	rebindCode := oauthRebindCookieCode(r)
	if rebindCode != "" {
		s.clearOAuthRebindCookie(w, r)
	} else {
		rebindCode = oauthRebindCode(r)
	}
	var user store.User
	if rebindCode != "" {
		// A rebind confirmation was presented: the new identity must have been
		// fully verified above and match the existing account's pre-approved
		// issuer|sub and email. The store consumes the code, swaps external_id,
		// bumps auth_epoch and audits the change.
		rebound, ok := s.completeOAuthRebind(w, r, provider, subject, email, rebindCode)
		if !ok {
			return
		}
		user = rebound
	} else {
		user, err = s.store.OAuthUser(r.Context(), store.OAuthIdentity{
			Provider: provider.Provider, Subject: subject, Email: email, Username: username, OrganizationID: organizationID,
		})
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
	}
	if !user.IsActive {
		_ = s.store.RecordAudit(r.Context(), store.AuditEntry{
			UserID: &user.ID, Action: "oauth.login_failed", EntityType: "user", EntityID: &user.ID,
			Changes:   map[string]any{"provider": provider.Provider, "reason": "inactive"},
			IPAddress: stringPointer(auditClientIP(r)), UserAgent: auditUserAgent(r),
		})
		writeDetail(w, http.StatusForbidden, "用户已被禁用", nil)
		return
	}
	if provider.Provider == "oidc" && wantsBrowserOIDCHandoff(r) {
		s.browserOIDCLogin(w, r, user, email)
		return
	}
	access, err := security.IssueToken(s.cfg.JWTSecret, user.ID, user.AuthEpoch, s.cfg.JWTExpireMin)
	if err != nil {
		writeDetail(w, 500, "无法创建访问令牌", nil)
		return
	}
	_ = s.store.RecordAudit(r.Context(), store.AuditEntry{
		UserID: &user.ID, Action: "oauth.login", EntityType: "user", EntityID: &user.ID,
		Changes:   map[string]any{"provider": provider.Provider, "email": email},
		IPAddress: stringPointer(auditClientIP(r)), UserAgent: auditUserAgent(r),
	})
	writeJSON(w, 200, map[string]any{"access_token": access, "token_type": "bearer", "user": toUserResponse(user)})
}

// wantsBrowserOIDCHandoff reports whether the callback came from a browser
// navigation (the IdP redirect) instead of a programmatic client. Programmatic
// callers keep receiving the JSON token response; browser navigations receive
// a same-origin redirect carrying only a one-time handoff code in the fragment,
// so the access token never enters a URL, referrer or access log.
func wantsBrowserOIDCHandoff(r *http.Request) bool {
	if r.Method != http.MethodGet {
		return false
	}
	if strings.EqualFold(strings.TrimSpace(r.Header.Get("Sec-Fetch-Mode")), "navigate") {
		return true
	}
	if strings.EqualFold(strings.TrimSpace(r.Header.Get("Sec-Fetch-Dest")), "document") {
		return true
	}
	return strings.Contains(strings.ToLower(r.Header.Get("Accept")), "text/html")
}

// browserOIDCLogin completes a browser OIDC login: it records the login audit
// and redirects to the fixed frontend login page with a single-use handoff code
// in the URL fragment. The target is a constant, so no request value can turn
// this into an open redirect.
func (s *Server) browserOIDCLogin(w http.ResponseWriter, r *http.Request, user store.User, email string) {
	code, err := randomURLToken(32)
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "无法创建登录交接", nil)
		return
	}
	if err := s.store.CreateOIDCHandoff(r.Context(), sha256Hex(code), user.ID, oidcHandoffTTL); err != nil {
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	_ = s.store.RecordAudit(r.Context(), store.AuditEntry{
		UserID: &user.ID, Action: "oauth.login", EntityType: "user", EntityID: &user.ID,
		Changes:   map[string]any{"provider": "oidc", "email": email},
		IPAddress: stringPointer(auditClientIP(r)), UserAgent: auditUserAgent(r),
	})
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Referrer-Policy", "no-referrer")
	http.Redirect(w, r, oidcLoginPage+"#"+oidcHandoffField+"="+url.QueryEscape(code), http.StatusSeeOther)
}

type oidcHandoffRequest struct {
	Code string `json:"code"`
}

// oidcHandoffExchange trades the one-time browser handoff code for the same
// JWT session the JSON callback issues. The code is hashed at rest and consumed
// atomically, so a replay, an expired code or an unknown code answers 401.
func (s *Server) oidcHandoffExchange(w http.ResponseWriter, r *http.Request) {
	if s.cfg.OAuth.OIDCClientID == "" || s.cfg.OAuth.OIDCTokenURL == "" {
		writeDetail(w, http.StatusNotImplemented, "OIDC 未配置", nil)
		return
	}
	var request oidcHandoffRequest
	if err := json.NewDecoder(io.LimitReader(r.Body, 4096)).Decode(&request); err != nil || strings.TrimSpace(request.Code) == "" {
		writeDetail(w, http.StatusUnprocessableEntity, "缺少登录交接码", nil)
		return
	}
	userID, err := s.store.ConsumeOIDCHandoff(r.Context(), sha256Hex(strings.TrimSpace(request.Code)))
	if err != nil {
		if errors.Is(err, store.ErrOIDCStateInvalid) {
			writeDetail(w, http.StatusUnauthorized, "登录交接码无效或已过期", nil)
			return
		}
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	user, err := s.store.UserByID(r.Context(), userID)
	if err != nil {
		writeDetail(w, http.StatusUnauthorized, "登录交接码无效或已过期", nil)
		return
	}
	if !user.IsActive {
		writeDetail(w, http.StatusForbidden, "用户已被禁用", nil)
		return
	}
	access, err := security.IssueToken(s.cfg.JWTSecret, user.ID, user.AuthEpoch, s.cfg.JWTExpireMin)
	if err != nil {
		writeDetail(w, 500, "无法创建访问令牌", nil)
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	writeJSON(w, 200, map[string]any{"access_token": access, "token_type": "bearer", "user": toUserResponse(user)})
}

// oidcJWK is one JSON Web Key from the provider's JWKS document.
type oidcJWK struct {
	Kty string `json:"kty"`
	Kid string `json:"kid"`
	Use string `json:"use"`
	Alg string `json:"alg"`
	N   string `json:"n"`
	E   string `json:"e"`
	Crv string `json:"crv"`
	X   string `json:"x"`
	Y   string `json:"y"`
}

type cachedJWKS struct {
	keys    []oidcJWK
	expires time.Time
}

var (
	oidcJWKSCacheMu sync.Mutex
	oidcJWKSCache   = map[string]cachedJWKS{}
)

// fetchOIDCJWKS downloads and caches the provider signing keys for five minutes.
func (s *Server) fetchOIDCJWKS(ctx context.Context, target string) ([]oidcJWK, error) {
	oidcJWKSCacheMu.Lock()
	if entry, ok := oidcJWKSCache[target]; ok && time.Now().Before(entry.expires) {
		keys := entry.keys
		oidcJWKSCacheMu.Unlock()
		return keys, nil
	}
	oidcJWKSCacheMu.Unlock()
	raw, err := s.oauthFetch(ctx, target, http.MethodGet, nil, "")
	if err != nil {
		return nil, fmt.Errorf("JWKS 获取失败: %w", err)
	}
	var document struct {
		Keys []oidcJWK `json:"keys"`
	}
	if err := json.Unmarshal(raw, &document); err != nil {
		return nil, fmt.Errorf("JWKS 响应无法解析")
	}
	if len(document.Keys) == 0 {
		return nil, fmt.Errorf("JWKS 未包含签名密钥")
	}
	oidcJWKSCacheMu.Lock()
	oidcJWKSCache[target] = cachedJWKS{keys: document.Keys, expires: time.Now().Add(oidcJWKSTTL)}
	oidcJWKSCacheMu.Unlock()
	return document.Keys, nil
}

// verifyOIDCIDToken verifies the id_token signature against the JWKS document
// and checks iss, aud, exp/nbf and nonce before any claim is trusted.
func (s *Server) verifyOIDCIDToken(ctx context.Context, tokenResponse map[string]any, expectedNonce string) (map[string]any, error) {
	raw, _ := tokenResponse["id_token"].(string)
	if raw == "" {
		return nil, fmt.Errorf("id_token 缺失")
	}
	parts := strings.Split(raw, ".")
	if len(parts) != 3 {
		return nil, fmt.Errorf("id_token 格式无效")
	}
	headerBytes, err := base64.RawURLEncoding.DecodeString(parts[0])
	if err != nil {
		return nil, fmt.Errorf("id_token 头部无效")
	}
	var header struct {
		Alg string `json:"alg"`
		Kid string `json:"kid"`
		Typ string `json:"typ"`
	}
	if err := json.Unmarshal(headerBytes, &header); err != nil {
		return nil, fmt.Errorf("id_token 头部无效")
	}
	signature, err := base64.RawURLEncoding.DecodeString(parts[2])
	if err != nil {
		return nil, fmt.Errorf("id_token 签名无效")
	}
	payloadBytes, err := base64.RawURLEncoding.DecodeString(parts[1])
	if err != nil {
		return nil, fmt.Errorf("id_token 载荷无效")
	}
	cfg := s.cfg.OAuth
	if cfg.OIDCJWKSURL == "" {
		return nil, fmt.Errorf("未配置 JWKS 地址")
	}
	keys, err := s.fetchOIDCJWKS(ctx, cfg.OIDCJWKSURL)
	if err != nil {
		return nil, err
	}
	if err := verifyJWTSignature(header.Alg, header.Kid, keys, parts[0]+"."+parts[1], signature); err != nil {
		return nil, err
	}
	var claims map[string]any
	if err := json.Unmarshal(payloadBytes, &claims); err != nil {
		return nil, fmt.Errorf("id_token 载荷无效")
	}
	if cfg.OIDCIssuer == "" {
		return nil, fmt.Errorf("未配置 OIDC issuer，拒绝信任未校验的签发方")
	}
	if claimString(claims, "iss") != cfg.OIDCIssuer {
		return nil, fmt.Errorf("id_token 签发方不匹配")
	}
	if !audienceContains(claims["aud"], cfg.OIDCClientID) {
		return nil, fmt.Errorf("id_token 受众不匹配")
	}
	exp, ok := claimNumber(claims["exp"])
	if !ok || time.Unix(int64(exp), 0).Before(time.Now().Add(-oidcClockSkew)) {
		return nil, fmt.Errorf("id_token 已过期")
	}
	if nbf, ok := claimNumber(claims["nbf"]); ok && time.Unix(int64(nbf), 0).After(time.Now().Add(oidcClockSkew)) {
		return nil, fmt.Errorf("id_token 尚未生效")
	}
	if expectedNonce != "" && subtle.ConstantTimeCompare([]byte(claimString(claims, "nonce")), []byte(expectedNonce)) != 1 {
		return nil, fmt.Errorf("id_token nonce 不匹配")
	}
	return claims, nil
}

func jwtDigest(alg, signingInput string) (crypto.Hash, []byte) {
	var hash crypto.Hash
	switch alg {
	case "RS256", "ES256":
		hash = crypto.SHA256
	case "RS384", "ES384":
		hash = crypto.SHA384
	case "RS512", "ES512":
		hash = crypto.SHA512
	default:
		return 0, nil
	}
	switch hash {
	case crypto.SHA256:
		sum := sha256.Sum256([]byte(signingInput))
		return hash, sum[:]
	case crypto.SHA384:
		sum := sha512.Sum384([]byte(signingInput))
		return hash, sum[:]
	default:
		sum := sha512.Sum512([]byte(signingInput))
		return hash, sum[:]
	}
}

// verifyJWTSignature checks a JWS signature with the matching JWKS key. Only
// RSA PKCS#1 v1.5 and ECDSA algorithms are accepted; "none" and every HMAC
// algorithm are refused so a token can never choose its own verification key.
func verifyJWTSignature(alg, kid string, keys []oidcJWK, signingInput string, signature []byte) error {
	if alg == "" || alg == "none" || strings.HasPrefix(alg, "HS") {
		return fmt.Errorf("不支持的签名算法 %s", alg)
	}
	hash, digest := jwtDigest(alg, signingInput)
	if hash == 0 {
		return fmt.Errorf("不支持的签名算法 %s", alg)
	}
	for _, key := range keys {
		if kid != "" && key.Kid != "" && key.Kid != kid {
			continue
		}
		switch {
		case strings.HasPrefix(alg, "RS") && key.Kty == "RSA":
			public, err := rsaPublicKey(key)
			if err != nil {
				continue
			}
			if rsa.VerifyPKCS1v15(public, hash, digest, signature) == nil {
				return nil
			}
		case strings.HasPrefix(alg, "ES") && key.Kty == "EC":
			public, err := ecPublicKey(key)
			if err != nil {
				continue
			}
			if len(signature)%2 != 0 {
				continue
			}
			half := len(signature) / 2
			r := new(big.Int).SetBytes(signature[:half])
			s := new(big.Int).SetBytes(signature[half:])
			if ecdsa.Verify(public, digest, r, s) {
				return nil
			}
		}
	}
	return fmt.Errorf("id_token 签名校验失败")
}

func rsaPublicKey(key oidcJWK) (*rsa.PublicKey, error) {
	modulus, err := base64.RawURLEncoding.DecodeString(key.N)
	if err != nil || len(modulus) == 0 {
		return nil, fmt.Errorf("RSA 模数无效")
	}
	exponentBytes, err := base64.RawURLEncoding.DecodeString(key.E)
	if err != nil || len(exponentBytes) == 0 {
		return nil, fmt.Errorf("RSA 指数无效")
	}
	exponent := new(big.Int).SetBytes(exponentBytes)
	if !exponent.IsInt64() || exponent.Int64() <= 0 {
		return nil, fmt.Errorf("RSA 指数无效")
	}
	return &rsa.PublicKey{N: new(big.Int).SetBytes(modulus), E: int(exponent.Int64())}, nil
}

func ecPublicKey(key oidcJWK) (*ecdsa.PublicKey, error) {
	var curve elliptic.Curve
	switch key.Crv {
	case "P-256":
		curve = elliptic.P256()
	case "P-384":
		curve = elliptic.P384()
	case "P-521":
		curve = elliptic.P521()
	default:
		return nil, fmt.Errorf("不支持的椭圆曲线")
	}
	xBytes, err := base64.RawURLEncoding.DecodeString(key.X)
	if err != nil || len(xBytes) == 0 {
		return nil, fmt.Errorf("EC 公钥无效")
	}
	yBytes, err := base64.RawURLEncoding.DecodeString(key.Y)
	if err != nil || len(yBytes) == 0 {
		return nil, fmt.Errorf("EC 公钥无效")
	}
	return &ecdsa.PublicKey{Curve: curve, X: new(big.Int).SetBytes(xBytes), Y: new(big.Int).SetBytes(yBytes)}, nil
}

func claimString(claims map[string]any, key string) string {
	value, _ := claims[key].(string)
	return value
}

func claimNumber(value any) (float64, bool) {
	switch typed := value.(type) {
	case float64:
		return typed, true
	case int64:
		return float64(typed), true
	case json.Number:
		parsed, err := typed.Float64()
		return parsed, err == nil
	default:
		return 0, false
	}
}

func audienceContains(value any, clientID string) bool {
	switch typed := value.(type) {
	case string:
		return typed == clientID
	case []any:
		for _, item := range typed {
			if text, ok := item.(string); ok && text == clientID {
				return true
			}
		}
	}
	return false
}
