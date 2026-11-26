package api

import (
	"context"
	"encoding/json"
	"fmt"
	"github.com/woyin/RDTools/backend-go/internal/outboundhttp"
	"github.com/woyin/RDTools/backend-go/internal/security"
	"io"
	"net/http"
	"net/url"
	"strings"
)

// RegisterOAuthRoutes registers Microsoft login and Microsoft, GitHub and OIDC callbacks.
func (s *Server) RegisterOAuthRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/auth/microsoft/login", s.microsoftLogin)
	mux.HandleFunc("GET /api/v1/auth/microsoft/callback", s.oauthCallback)
	mux.HandleFunc("GET /api/v1/auth/oauth/github/callback", s.oauthCallback)
	mux.HandleFunc("POST /api/v1/auth/oauth/oidc/callback", s.oauthCallback)
}
func (s *Server) microsoftLogin(w http.ResponseWriter, r *http.Request) {
	cfg := s.cfg.OAuth
	target := "https://login.microsoftonline.com/" + cfg.MicrosoftTenantID + "/oauth2/v2.0/authorize?client_id=" + cfg.MicrosoftClientID + "&response_type=code&redirect_uri=" + cfg.MicrosoftRedirectURI + "&scope=openid+profile+email"
	writeJSON(w, 200, map[string]string{"auth_url": target, "message": "请访问 auth_url 进行 Microsoft 登录"})
}
func oauthJSON(ctx context.Context, target, method string, form url.Values, token string) (map[string]any, error) {
	client, err := outboundhttp.Client(ctx, target)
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
	var result map[string]any
	if err := json.NewDecoder(response.Body).Decode(&result); err != nil {
		return nil, err
	}
	return result, nil
}

// oauthCallback reads provider-specific callback input before exchanging it for a local authentication response.
func (s *Server) oauthCallback(w http.ResponseWriter, r *http.Request) {
	if !r.URL.Query().Has("code") {
		writeFieldErrors(w, missingField("query", "code"))
		return
	}
	code := r.URL.Query().Get("code")
	cfg := s.cfg.OAuth
	provider, label, tokenURL, profileURL, clientID, clientSecret, redirect := "microsoft", "Microsoft", "https://login.microsoftonline.com/"+cfg.MicrosoftTenantID+"/oauth2/v2.0/token", "https://graph.microsoft.com/v1.0/me", cfg.MicrosoftClientID, cfg.MicrosoftClientSecret, cfg.MicrosoftRedirectURI
	if strings.Contains(r.URL.Path, "/github/") {
		provider, label, tokenURL, profileURL, clientID, clientSecret, redirect = "github", "GitHub", "https://github.com/login/oauth/access_token", "https://api.github.com/user", cfg.GitHubClientID, cfg.GitHubClientSecret, ""
		if clientID == "" {
			writeDetail(w, 501, "GitHub OAuth 未配置", nil)
			return
		}
	}
	if strings.Contains(r.URL.Path, "/oidc/") {
		provider, label, tokenURL, profileURL, clientID, clientSecret, redirect = "oidc", "OIDC", cfg.OIDCTokenURL, cfg.OIDCProfileURL, cfg.OIDCClientID, cfg.OIDCClientSecret, ""
		if clientID == "" || tokenURL == "" {
			writeDetail(w, 501, "OIDC 未配置", nil)
			return
		}
	}
	failure := func(err error) {
		prefix := label + " OAuth 失败: "
		if provider == "oidc" {
			prefix = "OIDC 认证失败: "
		}
		writeDetail(w, 502, prefix+err.Error(), nil)
	}
	tokenResponse, err := oauthJSON(r.Context(), tokenURL, "POST", url.Values{"grant_type": {"authorization_code"}, "code": {code}, "redirect_uri": {redirect}, "client_id": {clientID}, "client_secret": {clientSecret}}, "")
	if err != nil {
		failure(err)
		return
	}
	token, ok := tokenResponse["access_token"].(string)
	if !ok {
		failure(fmt.Errorf("access_token missing"))
		return
	}
	profile, err := oauthJSON(r.Context(), profileURL, "GET", nil, token)
	if err != nil {
		failure(err)
		return
	}
	text := func(key string) string { value, _ := profile[key].(string); return value }
	email, username := "", ""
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
	case "oidc":
		email = text("email")
		username = text("name")
		if username == "" {
			username = text("preferred_username")
			if _, exists := profile["preferred_username"]; !exists {
				username = strings.Split(email, "@")[0]
			}
		}
	}
	if email == "" {
		message := "无法获取 " + label + " 账户邮箱"
		writeDetail(w, 400, message, nil)
		return
	}
	user, err := s.store.OAuthUser(r.Context(), email, username, provider)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	access, err := security.IssueToken(s.cfg.JWTSecret, user.ID, user.AuthEpoch, s.cfg.JWTExpireMin)
	if err != nil {
		writeDetail(w, 500, "无法创建访问令牌", nil)
		return
	}
	writeJSON(w, 200, map[string]any{"access_token": access, "token_type": "bearer", "user": toUserResponse(user)})
}
