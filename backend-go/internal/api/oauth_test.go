package api

import (
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"math/big"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestOAuthUnavailableAndBoundary(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	handler := h.Server.Handler()
	for _, tc := range []struct {
		method, path string
		status       int
	}{{"GET", "/api/v1/auth/oauth/github/callback?code=abc", 501}, {"POST", "/api/v1/auth/oauth/oidc/callback?code=abc", 501}, {"GET", "/api/v1/auth/microsoft/callback", 422}} {
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, httptest.NewRequest(tc.method, tc.path, nil))
		if w.Code != tc.status {
			t.Fatalf("%s: %d %s", tc.path, w.Code, w.Body.String())
		}
	}
	h.Server.cfg.OAuth.OIDCClientID = "client"
	h.Server.cfg.OAuth.OIDCTokenURL = "http://127.0.0.1:9/token"
	// A state is required before the token exchange is attempted, so seed one:
	// the boundary check below still proves the outbound client refuses a local
	// address.
	state := "boundary-state-" + harnessSuffix(t)
	if err := h.Server.store.CreateOIDCLoginState(context.Background(), "oidc", sha256Hex(state), "nonce", "verifier", "", time.Minute); err != nil {
		t.Fatal(err)
	}
	request := httptest.NewRequest("POST", "/api/v1/auth/oauth/oidc/callback?code=abc&state="+state, nil)
	request.AddCookie(&http.Cookie{Name: oidcStateCookie, Value: state})
	w := httptest.NewRecorder()
	handler.ServeHTTP(w, request)
	if w.Code != 502 || !strings.Contains(w.Body.String(), "出站 URL 不允许指向本地或私有网络") {
		t.Fatalf("OAuth boundary: %d %s", w.Code, w.Body.String())
	}
}

func TestOAuthIdentityPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	ctx := context.Background()
	suffix := harnessSuffix(t)
	email := "oauth-" + suffix + "@example.com"
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM audit_logs WHERE user_id IN (SELECT id FROM users WHERE email=$1)`, email); err != nil {
			t.Error(err)
		}
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM users WHERE email=$1`, email); err != nil {
			t.Error(err)
		}
	})
	existing, err := h.Server.store.UserByID(ctx, h.UserID)
	if err != nil {
		t.Fatal(err)
	}
	binding := store.OAuthIdentity{Provider: "oidc", Subject: "issuer-a|sub-1", Email: email, Username: existing.Username}
	created, err := h.Server.store.OAuthUser(ctx, binding)
	if err != nil {
		t.Fatal(err)
	}
	if created.Username != existing.Username+"_1" || created.Role != "developer" || created.HashedPassword != nil ||
		created.ExternalID == nil || *created.ExternalID != "oidc:issuer-a|sub-1" {
		t.Fatalf("new OAuth identity: %+v", created)
	}
	// The external identity binding is audited.
	var bound int
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM audit_logs WHERE action='oauth.bind' AND user_id=$1::uuid`, created.ID).Scan(&bound); err != nil {
		t.Fatal(err)
	}
	if bound != 1 {
		t.Fatalf("oauth.bind audit rows: %d", bound)
	}
	// The same provider+subject binding reuses the same account.
	matched, err := h.Server.store.OAuthUser(ctx, store.OAuthIdentity{Provider: "oidc", Subject: "issuer-a|sub-1", Email: email, Username: "ignored"})
	if err != nil || matched.ID != created.ID {
		t.Fatalf("match existing binding: %+v %v", matched, err)
	}
	// A different provider or subject asserting the same email is a 409; the
	// account is never linked or migrated by email alone.
	for _, other := range []store.OAuthIdentity{
		{Provider: "github", Subject: "1", Email: email, Username: "ignored"},
		{Provider: "oidc", Subject: "issuer-a|sub-2", Email: email, Username: "ignored"},
	} {
		if _, err := h.Server.store.OAuthUser(ctx, other); err == nil {
			t.Fatalf("email-only takeover must be refused: %+v", other)
		}
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET user_kind='agent' WHERE id=$1::uuid`, created.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Server.store.OAuthUser(ctx, binding); err == nil {
		t.Fatal("agent OAuth must be rejected")
	}
}

// waveDIdP is a local OpenID Connect identity provider: it publishes a JWKS
// document and answers the token endpoint with a signed id_token whose claims a
// test can mutate to exercise each verification branch.
type waveDIdP struct {
	server       *httptest.Server
	issuer       string
	key          *rsa.PrivateKey
	signKey      *rsa.PrivateKey
	kid          string
	alg          string
	email        string
	displayName  string
	nonce        string
	challenge    string
	lastVerifier string
	mutate       func(map[string]any)
}

func waveDBase64URL(value []byte) string { return base64.RawURLEncoding.EncodeToString(value) }

func newWaveDIdP(t *testing.T) *waveDIdP {
	t.Helper()
	key, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	idp := &waveDIdP{issuer: "http://idp.wave-d.test", key: key, signKey: key, kid: "wave-d-key", alg: "RS256"}
	mux := http.NewServeMux()
	mux.HandleFunc("/jwks", func(w http.ResponseWriter, r *http.Request) {
		_ = json.NewEncoder(w).Encode(map[string]any{"keys": []map[string]any{{
			"kty": "RSA", "kid": idp.kid, "alg": "RS256", "use": "sig",
			"n": waveDBase64URL(idp.key.N.Bytes()),
			"e": waveDBase64URL(big.NewInt(int64(idp.key.E)).Bytes()),
		}}})
	})
	mux.HandleFunc("/token", func(w http.ResponseWriter, r *http.Request) {
		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad form", http.StatusBadRequest)
			return
		}
		if r.Form.Get("grant_type") != "authorization_code" || r.Form.Get("code") != "idp-code" || r.Form.Get("client_id") != "test-client" {
			http.Error(w, "bad grant", http.StatusBadRequest)
			return
		}
		idp.lastVerifier = r.Form.Get("code_verifier")
		if idp.challenge != "" {
			sum := sha256.Sum256([]byte(idp.lastVerifier))
			if waveDBase64URL(sum[:]) != idp.challenge {
				http.Error(w, "pkce mismatch", http.StatusBadRequest)
				return
			}
		}
		claims := map[string]any{
			"iss": idp.issuer, "aud": "test-client", "sub": "idp-subject-1",
			"email": idp.email, "email_verified": true, "name": idp.displayName, "nonce": idp.nonce,
			"iat": time.Now().Unix(), "exp": time.Now().Add(5 * time.Minute).Unix(),
		}
		if idp.mutate != nil {
			idp.mutate(claims)
		}
		headerJSON, _ := json.Marshal(map[string]any{"alg": idp.alg, "typ": "JWT", "kid": idp.kid})
		payloadJSON, _ := json.Marshal(claims)
		signingInput := waveDBase64URL(headerJSON) + "." + waveDBase64URL(payloadJSON)
		digest := sha256.Sum256([]byte(signingInput))
		signature, err := rsa.SignPKCS1v15(rand.Reader, idp.signKey, crypto.SHA256, digest[:])
		if err != nil {
			http.Error(w, "sign", http.StatusInternalServerError)
			return
		}
		_ = json.NewEncoder(w).Encode(map[string]any{
			"access_token": "idp-access-token", "token_type": "Bearer",
			"id_token": signingInput + "." + waveDBase64URL(signature),
		})
	})
	idp.server = httptest.NewServer(mux)
	t.Cleanup(idp.server.Close)
	return idp
}

// TestOIDCLoginFlowPG drives the OIDC authorization-code flow against the local
// identity provider: state, PKCE, nonce, JWKS signature, iss/aud/exp checks and
// one-time state consumption, all on real PostgreSQL state rows.
func TestOAuthOIDCLoginFlowPG(t *testing.T) {
	h := newWaveDHarness(t, nil)
	idp := newWaveDIdP(t)
	previous := oauthHTTPClient
	oauthHTTPClient = func(ctx context.Context, target string) (*http.Client, error) {
		return &http.Client{Timeout: 5 * time.Second}, nil
	}
	t.Cleanup(func() { oauthHTTPClient = previous })

	h.Server.cfg.OAuth.OIDCClientID = "test-client"
	h.Server.cfg.OAuth.OIDCClientSecret = "test-client-secret"
	h.Server.cfg.OAuth.OIDCTokenURL = idp.server.URL + "/token"
	h.Server.cfg.OAuth.OIDCJWKSURL = idp.server.URL + "/jwks"
	h.Server.cfg.OAuth.OIDCAuthorizeURL = idp.server.URL + "/authorize"
	h.Server.cfg.OAuth.OIDCIssuer = idpIssuer(idp)
	h.Server.cfg.OAuth.OIDCScopes = "openid email profile"
	h.Server.cfg.OAuth.OIDCRedirectURI = "http://localhost/api/v1/auth/oauth/oidc/callback"

	suffix := harnessSuffix(t)
	idp.email = "oidc-" + suffix + "@example.test"
	idp.displayName = "OIDC 测试用户"

	startLogin := func() (*url.URL, string, *http.Cookie) {
		t.Helper()
		w := waveDDo(h, "GET", "/api/v1/auth/oidc/login", nil, nil)
		if w.Code != http.StatusOK {
			t.Fatalf("oidc login: %d %s", w.Code, w.Body.String())
		}
		body := waveDJSON(t, w)
		if _, present := body["state"]; present {
			t.Fatal("state must not be repeated in the response body")
		}
		raw, _ := body["auth_url"].(string)
		authURL, err := url.Parse(raw)
		if err != nil {
			t.Fatalf("auth_url %q: %v", raw, err)
		}
		var cookie *http.Cookie
		for _, candidate := range w.Result().Cookies() {
			if candidate.Name == oidcStateCookie {
				cookie = candidate
			}
		}
		if cookie == nil || cookie.Value == "" || !cookie.HttpOnly {
			t.Fatalf("state cookie: %+v", cookie)
		}
		return authURL, authURL.Query().Get("state"), cookie
	}
	callback := func(state string, cookie *http.Cookie) *httptest.ResponseRecorder {
		t.Helper()
		request := httptest.NewRequest("GET", "/api/v1/auth/oauth/oidc/callback?code=idp-code&state="+url.QueryEscape(state), nil)
		if cookie != nil {
			request.AddCookie(cookie)
		}
		recorder := httptest.NewRecorder()
		h.Handler.ServeHTTP(recorder, request)
		return recorder
	}
	// expectFailure runs one login and returns the callback status/body after
	// applying the claim mutation.
	expectFailure := func(name string, status int, fragment string, prepare func()) {
		t.Helper()
		idp.mutate, idp.alg, idp.signKey = nil, "RS256", idp.key
		authURL, state, cookie := startLogin()
		idp.nonce = authURL.Query().Get("nonce")
		idp.challenge = authURL.Query().Get("code_challenge")
		prepare()
		w := callback(state, cookie)
		if w.Code != status || !strings.Contains(w.Body.String(), fragment) {
			t.Fatalf("%s: %d %s", name, w.Code, w.Body.String())
		}
	}

	authURL, state, stateCookie := startLogin()
	query := authURL.Query()
	for key, want := range map[string]string{
		"response_type": "code", "client_id": "test-client", "scope": "openid email profile",
		"redirect_uri": "http://localhost/api/v1/auth/oauth/oidc/callback", "code_challenge_method": "S256",
	} {
		if got := query.Get(key); got != want {
			t.Fatalf("auth_url %s=%q want %q", key, got, want)
		}
	}
	nonce := query.Get("nonce")
	if nonce == "" || state == "" || query.Get("code_challenge") == "" {
		t.Fatalf("auth_url missing state/nonce/challenge: %s", authURL.String())
	}
	var storedNonce, verifier, redirect string
	var consumedAt *time.Time
	if err := h.Pool.QueryRow(context.Background(),
		`SELECT nonce, code_verifier, redirect_uri, consumed_at FROM oauth_login_states WHERE state_hash=$1`,
		sha256Hex(state)).Scan(&storedNonce, &verifier, &redirect, &consumedAt); err != nil {
		t.Fatalf("login state row: %v", err)
	}
	if storedNonce != nonce || consumedAt != nil || redirect != "http://localhost/api/v1/auth/oauth/oidc/callback" {
		t.Fatalf("stored state nonce=%q consumed=%v redirect=%q", storedNonce, consumedAt, redirect)
	}
	challenge := sha256.Sum256([]byte(verifier))
	if waveDBase64URL(challenge[:]) != query.Get("code_challenge") {
		t.Fatal("code_challenge is not S256(code_verifier)")
	}

	// Happy path: the callback consumes the state, presents the PKCE verifier
	// and accepts the signed id_token.
	idp.nonce = nonce
	idp.challenge = query.Get("code_challenge")
	w := callback(state, stateCookie)
	if w.Code != http.StatusOK {
		t.Fatalf("callback: %d %s", w.Code, w.Body.String())
	}
	body := waveDJSON(t, w)
	token, _ := body["access_token"].(string)
	if token == "" {
		t.Fatalf("callback returned no access token: %s", w.Body.String())
	}
	userBody := body["user"].(map[string]any)
	if userBody["email"] != idp.email {
		t.Fatalf("callback user: %v", userBody)
	}
	if idp.lastVerifier != verifier {
		t.Fatalf("token request did not present the stored PKCE verifier")
	}
	if err := h.Pool.QueryRow(context.Background(),
		`SELECT consumed_at FROM oauth_login_states WHERE state_hash=$1`, sha256Hex(state)).Scan(&consumedAt); err != nil {
		t.Fatal(err)
	}
	if consumedAt == nil {
		t.Fatal("state was not marked consumed")
	}
	if me := waveDDo(h, "GET", "/api/v1/auth/me", nil, waveDBearer(token)); me.Code != http.StatusOK {
		t.Fatalf("issued token: %d %s", me.Code, me.Body.String())
	}
	var logins, binds int
	if err := h.Pool.QueryRow(context.Background(), `SELECT count(*) FROM audit_logs WHERE action='oauth.login' AND changes LIKE '%oidc%'`).Scan(&logins); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(context.Background(), `SELECT count(*) FROM audit_logs WHERE action='oauth.bind' AND changes LIKE '%oidc%'`).Scan(&binds); err != nil {
		t.Fatal(err)
	}
	if logins != 1 || binds != 1 {
		t.Fatalf("oauth audit rows login=%d bind=%d", logins, binds)
	}

	// The state is one-time: a replay is 401.
	if w := callback(state, stateCookie); w.Code != http.StatusUnauthorized {
		t.Fatalf("replay: %d %s", w.Code, w.Body.String())
	}
	// A missing or unknown state is 401 and never reaches the token endpoint.
	if w := waveDDo(h, "POST", "/api/v1/auth/oauth/oidc/callback?code=idp-code", nil, nil); w.Code != http.StatusUnauthorized {
		t.Fatalf("missing state: %d %s", w.Code, w.Body.String())
	}
	unknown := "unknown-state-" + suffix
	if w := callback(unknown, &http.Cookie{Name: oidcStateCookie, Value: unknown}); w.Code != http.StatusUnauthorized {
		t.Fatalf("unknown state: %d %s", w.Code, w.Body.String())
	}
	// An expired state is refused even though the row exists.
	expired := "expired-state-" + suffix
	if err := h.Server.store.CreateOIDCLoginState(context.Background(), "oidc", sha256Hex(expired), "n", "v", "", time.Minute); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(context.Background(),
		`UPDATE oauth_login_states SET expires_at = now() - interval '1 minute' WHERE state_hash=$1`, sha256Hex(expired)); err != nil {
		t.Fatal(err)
	}
	if w := callback(expired, &http.Cookie{Name: oidcStateCookie, Value: expired}); w.Code != http.StatusUnauthorized {
		t.Fatalf("expired state: %d %s", w.Code, w.Body.String())
	}

	// Each id_token verification branch rejects with 502 and creates no user.
	otherKey, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	expectFailure("signature", http.StatusBadGateway, "签名校验失败", func() { idp.signKey = otherKey })
	expectFailure("nonce", http.StatusBadGateway, "nonce 不匹配", func() { idp.mutate = func(c map[string]any) { c["nonce"] = "wrong-nonce" } })
	expectFailure("audience", http.StatusBadGateway, "受众不匹配", func() { idp.mutate = func(c map[string]any) { c["aud"] = "another-client" } })
	expectFailure("issuer", http.StatusBadGateway, "签发方不匹配", func() { idp.mutate = func(c map[string]any) { c["iss"] = "http://evil.example" } })
	expectFailure("expired", http.StatusBadGateway, "已过期", func() {
		idp.mutate = func(c map[string]any) { c["exp"] = time.Now().Add(-10 * time.Minute).Unix() }
	})
	expectFailure("alg none", http.StatusBadGateway, "不支持的签名算法", func() { idp.alg = "none" })

	var strangers int
	if err := h.Pool.QueryRow(context.Background(), `SELECT count(*) FROM users WHERE email=$1`, idp.email).Scan(&strangers); err != nil {
		t.Fatal(err)
	}
	if strangers != 1 {
		t.Fatalf("failed verifications created extra users: %d", strangers)
	}
}

// idpIssuer keeps the issuer name in one place for the test configuration.
func idpIssuer(idp *waveDIdP) string { return idp.issuer }

// TestOIDCSecurityBindingsPG pins the OIDC account-binding and callback state
// rules: an existing local account is never taken over by asserting its email,
// the id_token email must be verified, a new account is bound to issuer+subject
// and placed in the configured organization, the callback state must match the
// browser cookie, and the Secure flag follows TLS or trusted proxy config.
func TestOIDCSecurityBindingsPG(t *testing.T) {
	h := newWaveDHarness(t, nil)
	ctx := context.Background()
	idp := newWaveDIdP(t)
	previous := oauthHTTPClient
	oauthHTTPClient = func(ctx context.Context, target string) (*http.Client, error) {
		return &http.Client{Timeout: 5 * time.Second}, nil
	}
	t.Cleanup(func() { oauthHTTPClient = previous })

	var orgID string
	if err := h.Pool.QueryRow(ctx,
		`INSERT INTO organizations (id, slug, name, isolation_mode) VALUES (gen_random_uuid(), $1, 'OIDC 组织', 'strict') RETURNING id::text`,
		"oidc-org-"+harnessSuffix(t)).Scan(&orgID); err != nil {
		t.Fatal(err)
	}
	h.Server.cfg.OAuth.OIDCClientID = "test-client"
	h.Server.cfg.OAuth.OIDCClientSecret = "test-client-secret"
	h.Server.cfg.OAuth.OIDCTokenURL = idp.server.URL + "/token"
	h.Server.cfg.OAuth.OIDCJWKSURL = idp.server.URL + "/jwks"
	h.Server.cfg.OAuth.OIDCAuthorizeURL = idp.server.URL + "/authorize"
	h.Server.cfg.OAuth.OIDCIssuer = idp.issuer
	h.Server.cfg.OAuth.OIDCRedirectURI = "http://localhost/api/v1/auth/oauth/oidc/callback"
	h.Server.cfg.OAuth.OIDCOrganizationID = orgID

	suffix := harnessSuffix(t)
	startLogin := func(headers map[string]string) (*url.URL, string, *http.Cookie) {
		t.Helper()
		w := waveDDo(h, "GET", "/api/v1/auth/oidc/login", nil, headers)
		if w.Code != http.StatusOK {
			t.Fatalf("oidc login: %d %s", w.Code, w.Body.String())
		}
		raw, _ := waveDJSON(t, w)["auth_url"].(string)
		authURL, err := url.Parse(raw)
		if err != nil {
			t.Fatalf("auth_url %q: %v", raw, err)
		}
		var cookie *http.Cookie
		for _, candidate := range w.Result().Cookies() {
			if candidate.Name == oidcStateCookie {
				cookie = candidate
			}
		}
		if cookie == nil {
			t.Fatal("login did not set the state cookie")
		}
		return authURL, authURL.Query().Get("state"), cookie
	}
	prepare := func(authURL *url.URL) {
		idp.mutate, idp.alg, idp.signKey = nil, "RS256", idp.key
		idp.nonce = authURL.Query().Get("nonce")
		idp.challenge = authURL.Query().Get("code_challenge")
	}
	callback := func(state string, cookie *http.Cookie) *httptest.ResponseRecorder {
		request := httptest.NewRequest("GET", "/api/v1/auth/oauth/oidc/callback?code=idp-code&state="+url.QueryEscape(state), nil)
		if cookie != nil {
			request.AddCookie(cookie)
		}
		recorder := httptest.NewRecorder()
		h.Handler.ServeHTTP(recorder, request)
		return recorder
	}

	// 1. A verified email that matches an existing local administrator must not
	// take over that account.
	adminEmail := "oidc-admin-" + suffix + "@example.test"
	var adminID string
	if err := h.Pool.QueryRow(ctx,
		`INSERT INTO users (id, username, email, is_active, role, organization_id) VALUES (gen_random_uuid(), $1, $2, true, 'admin', $3::uuid) RETURNING id::text`,
		"oidc-admin-"+suffix, adminEmail, orgID).Scan(&adminID); err != nil {
		t.Fatal(err)
	}
	idp.email = adminEmail
	authURL, state, cookie := startLogin(nil)
	prepare(authURL)
	if w := callback(state, cookie); w.Code != http.StatusConflict {
		t.Fatalf("existing-account email takeover: %d %s", w.Code, w.Body.String())
	}
	var adminRole, adminEmailAfter string
	var adminExternal *string
	if err := h.Pool.QueryRow(ctx, `SELECT role, email, external_id FROM users WHERE id=$1::uuid`, adminID).Scan(&adminRole, &adminEmailAfter, &adminExternal); err != nil {
		t.Fatal(err)
	}
	if adminRole != "admin" || adminEmailAfter != adminEmail || adminExternal != nil {
		t.Fatalf("admin account was modified: role=%q email=%q ext=%v", adminRole, adminEmailAfter, adminExternal)
	}

	// 2. The callback state must match the state cookie: missing or mismatched
	// cookies are 401 and do not consume the pending state.
	newEmail := "oidc-new-" + suffix + "@example.test"
	idp.email = newEmail
	authURL, state, cookie = startLogin(nil)
	prepare(authURL)
	if w := callback(state, nil); w.Code != http.StatusUnauthorized {
		t.Fatalf("callback without state cookie: %d %s", w.Code, w.Body.String())
	}
	if w := callback(state, &http.Cookie{Name: oidcStateCookie, Value: "not-the-state"}); w.Code != http.StatusUnauthorized {
		t.Fatalf("callback with mismatched state cookie: %d %s", w.Code, w.Body.String())
	}
	// 3. An unverified email is refused before any account is created.
	idp.mutate = func(c map[string]any) { c["email_verified"] = false }
	if w := callback(state, cookie); w.Code != http.StatusForbidden {
		t.Fatalf("unverified OIDC email: %d %s", w.Code, w.Body.String())
	}
	var emailCount int
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM users WHERE email=$1`, newEmail).Scan(&emailCount); err != nil || emailCount != 0 {
		t.Fatalf("unverified email created a user: %d %v", emailCount, err)
	}
	// A fresh login with a verified email and the matching cookie succeeds.
	authURL, state, cookie = startLogin(nil)
	prepare(authURL)
	w := callback(state, cookie)
	if w.Code != http.StatusOK {
		t.Fatalf("verified OIDC callback: %d %s", w.Code, w.Body.String())
	}
	userBody := waveDJSON(t, w)["user"].(map[string]any)
	createdID := userBody["id"].(string)
	var storedOrg string
	var storedExternal string
	if err := h.Pool.QueryRow(ctx, `SELECT organization_id::text, coalesce(external_id,'') FROM users WHERE id=$1::uuid`, createdID).Scan(&storedOrg, &storedExternal); err != nil {
		t.Fatal(err)
	}
	if storedOrg != orgID {
		t.Fatalf("new OIDC user organization: %q want %q", storedOrg, orgID)
	}
	if !strings.Contains(storedExternal, idp.issuer+"|idp-subject-1") {
		t.Fatalf("new OIDC user external binding: %q", storedExternal)
	}

	// 4. The same issuer+subject reuses the same account; a different subject
	// claiming the same verified email is refused with 409.
	authURL, state, cookie = startLogin(nil)
	prepare(authURL)
	if w := callback(state, cookie); w.Code != http.StatusOK {
		t.Fatalf("repeat OIDC login: %d %s", w.Code, w.Body.String())
	}
	if got := waveDJSON(t, w)["user"].(map[string]any)["id"].(string); got != createdID {
		t.Fatalf("repeat login created a new account: %s != %s", got, createdID)
	}
	authURL, state, cookie = startLogin(nil)
	prepare(authURL)
	idp.mutate = func(c map[string]any) { c["sub"] = "other-subject" }
	if w := callback(state, cookie); w.Code != http.StatusConflict {
		t.Fatalf("different subject with existing email: %d %s", w.Code, w.Body.String())
	}

	// 5. An unconfigured issuer fails closed instead of trusting any iss claim.
	h.Server.cfg.OAuth.OIDCIssuer = ""
	idp.email = "oidc-noiss-" + suffix + "@example.test"
	authURL, state, cookie = startLogin(nil)
	prepare(authURL)
	if w := callback(state, cookie); w.Code != http.StatusBadGateway {
		t.Fatalf("unconfigured issuer: %d %s", w.Code, w.Body.String())
	}
	h.Server.cfg.OAuth.OIDCIssuer = idp.issuer

	// 6. The Secure attribute follows TLS, the explicit config switch or a
	// trusted https reverse-proxy header.
	if _, _, secure := startLogin(map[string]string{"X-Forwarded-Proto": "https"}); !secure.Secure {
		t.Fatal("X-Forwarded-Proto https must mark the state cookie Secure")
	}
	if _, _, plain := startLogin(nil); plain.Secure {
		t.Fatal("plain http login must not mark the state cookie Secure")
	}
	h.Server.cfg.OAuth.OIDCCookieSecure = true
	if _, _, forced := startLogin(nil); !forced.Secure {
		t.Fatal("OIDCCookieSecure must mark the state cookie Secure")
	}
}

// TestOIDCBrowserHandoffPG covers the browser OIDC login handoff: a browser
// navigation callback redirects to the fixed login page with a one-time code in
// the URL fragment (never a token), the code is stored hashed, exchanged for
// the normal JWT session, and rejected on replay/expiry. A programmatic callback
// still receives the JSON token response.
func TestOIDCBrowserHandoffPG(t *testing.T) {
	h := newWaveDHarness(t, nil)
	idp := newWaveDIdP(t)
	previous := oauthHTTPClient
	oauthHTTPClient = func(ctx context.Context, target string) (*http.Client, error) {
		return &http.Client{Timeout: 5 * time.Second}, nil
	}
	t.Cleanup(func() { oauthHTTPClient = previous })

	h.Server.cfg.OAuth.OIDCClientID = "test-client"
	h.Server.cfg.OAuth.OIDCClientSecret = "test-client-secret"
	h.Server.cfg.OAuth.OIDCTokenURL = idp.server.URL + "/token"
	h.Server.cfg.OAuth.OIDCJWKSURL = idp.server.URL + "/jwks"
	h.Server.cfg.OAuth.OIDCAuthorizeURL = idp.server.URL + "/authorize"
	h.Server.cfg.OAuth.OIDCIssuer = idp.issuer
	h.Server.cfg.OAuth.OIDCRedirectURI = "http://localhost/api/v1/auth/oauth/oidc/callback"
	suffix := harnessSuffix(t)
	idp.email = "oidc-browser-" + suffix + "@example.test"
	idp.displayName = "OIDC 浏览器用户"

	startLogin := func() (*url.URL, string, *http.Cookie) {
		t.Helper()
		w := waveDDo(h, "GET", "/api/v1/auth/oidc/login", nil, nil)
		if w.Code != http.StatusOK {
			t.Fatalf("oidc login: %d %s", w.Code, w.Body.String())
		}
		raw, _ := waveDJSON(t, w)["auth_url"].(string)
		authURL, err := url.Parse(raw)
		if err != nil {
			t.Fatalf("auth_url %q: %v", raw, err)
		}
		var cookie *http.Cookie
		for _, candidate := range w.Result().Cookies() {
			if candidate.Name == oidcStateCookie {
				cookie = candidate
			}
		}
		if cookie == nil {
			t.Fatal("login did not set the state cookie")
		}
		idp.mutate, idp.alg, idp.signKey = nil, "RS256", idp.key
		idp.nonce = authURL.Query().Get("nonce")
		idp.challenge = authURL.Query().Get("code_challenge")
		return authURL, authURL.Query().Get("state"), cookie
	}
	callback := func(state string, cookie *http.Cookie, headers map[string]string) *httptest.ResponseRecorder {
		t.Helper()
		request := httptest.NewRequest("GET", "/api/v1/auth/oauth/oidc/callback?code=idp-code&state="+url.QueryEscape(state)+"&redirect=https://evil.example/steal&next=//evil.example", nil)
		if cookie != nil {
			request.AddCookie(cookie)
		}
		for name, value := range headers {
			request.Header.Set(name, value)
		}
		recorder := httptest.NewRecorder()
		h.Handler.ServeHTTP(recorder, request)
		return recorder
	}
	browserHeaders := map[string]string{"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document", "Accept": "text/html,application/xhtml+xml"}

	// A browser navigation callback answers 303 to the fixed login page with the
	// handoff code only in the fragment; no token and no caller-controlled host.
	_, state, cookie := startLogin()
	w := callback(state, cookie, browserHeaders)
	if w.Code != http.StatusSeeOther {
		t.Fatalf("browser callback: %d %s", w.Code, w.Body.String())
	}
	location := w.Header().Get("Location")
	if !strings.HasPrefix(location, oidcLoginPage+"#"+oidcHandoffField+"=") {
		t.Fatalf("browser redirect location: %q", location)
	}
	if strings.Contains(location, "evil.example") || strings.Contains(location, "access_token") || strings.Contains(location, "id_token") || strings.Contains(location, "eyJ") {
		t.Fatalf("browser redirect leaked token or external target: %q", location)
	}
	if w.Header().Get("Cache-Control") != "no-store" {
		t.Fatalf("callback cache header: %q", w.Header().Get("Cache-Control"))
	}
	code := strings.TrimPrefix(location, oidcLoginPage+"#"+oidcHandoffField+"=")
	if code == "" {
		t.Fatal("missing handoff code")
	}
	var userID string
	if err := h.Pool.QueryRow(context.Background(), `SELECT id::text FROM users WHERE email=$1`, idp.email).Scan(&userID); err != nil {
		t.Fatalf("handoff user: %v", err)
	}
	// Only the SHA-256 hash of the handoff code is persisted, bound to the user.
	var handoffs int
	if err := h.Pool.QueryRow(context.Background(),
		`SELECT count(*) FROM oauth_login_states WHERE provider=$1 AND state_hash=$2 AND nonce=$3 AND consumed_at IS NULL`,
		store.OIDCHandoffProvider, sha256Hex(code), userID).Scan(&handoffs); err != nil {
		t.Fatal(err)
	}
	if handoffs != 1 {
		t.Fatalf("hashed handoff rows: %d", handoffs)
	}
	if err := h.Pool.QueryRow(context.Background(),
		`SELECT count(*) FROM oauth_login_states WHERE state_hash=$1`, code).Scan(&handoffs); err != nil || handoffs != 0 {
		t.Fatalf("raw handoff code persisted: %d %v", handoffs, err)
	}

	// The code is exchanged once for the normal bearer session.
	exchange := func(value string) *httptest.ResponseRecorder {
		t.Helper()
		return waveDDo(h, "POST", "/api/v1/auth/oidc/handoff", map[string]string{"code": value}, nil)
	}
	exchanged := exchange(code)
	if exchanged.Code != http.StatusOK {
		t.Fatalf("handoff exchange: %d %s", exchanged.Code, exchanged.Body.String())
	}
	if exchanged.Header().Get("Cache-Control") != "no-store" {
		t.Fatalf("exchange cache header: %q", exchanged.Header().Get("Cache-Control"))
	}
	body := waveDJSON(t, exchanged)
	token, _ := body["access_token"].(string)
	if token == "" {
		t.Fatalf("exchange returned no token: %s", exchanged.Body.String())
	}
	if userBody, ok := body["user"].(map[string]any); !ok || userBody["email"] != idp.email {
		t.Fatalf("exchange user: %v", body["user"])
	}
	if me := waveDDo(h, "GET", "/api/v1/auth/me", nil, waveDBearer(token)); me.Code != http.StatusOK {
		t.Fatalf("handoff token: %d %s", me.Code, me.Body.String())
	}
	// A replay of the handoff code is 401 and issues no token.
	if replay := exchange(code); replay.Code != http.StatusUnauthorized || strings.Contains(replay.Body.String(), "access_token") {
		t.Fatalf("handoff replay: %d %s", replay.Code, replay.Body.String())
	}
	if unknown := exchange("unknown-handoff-" + suffix); unknown.Code != http.StatusUnauthorized {
		t.Fatalf("unknown handoff: %d %s", unknown.Code, unknown.Body.String())
	}
	if empty := exchange(""); empty.Code != http.StatusUnprocessableEntity {
		t.Fatalf("empty handoff: %d %s", empty.Code, empty.Body.String())
	}
	expiredCode := "expired-handoff-" + suffix
	if err := h.Server.store.CreateOIDCHandoff(context.Background(), sha256Hex(expiredCode), userID, time.Minute); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(context.Background(),
		`UPDATE oauth_login_states SET expires_at = now() - interval '1 minute' WHERE state_hash=$1`, sha256Hex(expiredCode)); err != nil {
		t.Fatal(err)
	}
	if expired := exchange(expiredCode); expired.Code != http.StatusUnauthorized {
		t.Fatalf("expired handoff: %d %s", expired.Code, expired.Body.String())
	}
	// The login state itself is still one-time: replaying the callback is 401.
	if replayCallback := callback(state, cookie, browserHeaders); replayCallback.Code != http.StatusUnauthorized {
		t.Fatalf("callback replay: %d %s", replayCallback.Code, replayCallback.Body.String())
	}

	// A programmatic client (no browser navigation headers) keeps the JSON
	// token response and never receives a redirect.
	_, state, cookie = startLogin()
	programmatic := callback(state, cookie, map[string]string{"Accept": "application/json"})
	if programmatic.Code != http.StatusOK || programmatic.Header().Get("Location") != "" {
		t.Fatalf("programmatic callback: %d location=%q %s", programmatic.Code, programmatic.Header().Get("Location"), programmatic.Body.String())
	}
	if token, _ := waveDJSON(t, programmatic)["access_token"].(string); token == "" {
		t.Fatal("programmatic callback must keep returning access_token JSON")
	}

	// A browser callback with a bad nonce fails closed and creates no handoff.
	var pendingBefore int
	if err := h.Pool.QueryRow(context.Background(),
		`SELECT count(*) FROM oauth_login_states WHERE provider=$1 AND consumed_at IS NULL`, store.OIDCHandoffProvider).Scan(&pendingBefore); err != nil {
		t.Fatal(err)
	}
	_, state, cookie = startLogin()
	idp.mutate = func(c map[string]any) { c["nonce"] = "wrong-nonce" }
	badNonce := callback(state, cookie, browserHeaders)
	if badNonce.Code != http.StatusBadGateway || badNonce.Header().Get("Location") != "" {
		t.Fatalf("browser nonce mismatch: %d location=%q %s", badNonce.Code, badNonce.Header().Get("Location"), badNonce.Body.String())
	}
	var pendingAfter int
	if err := h.Pool.QueryRow(context.Background(),
		`SELECT count(*) FROM oauth_login_states WHERE provider=$1 AND consumed_at IS NULL`, store.OIDCHandoffProvider).Scan(&pendingAfter); err != nil || pendingAfter != pendingBefore {
		t.Fatalf("nonce failure left a new pending handoff: before=%d after=%d %v", pendingBefore, pendingAfter, err)
	}
}
