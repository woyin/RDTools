package api

import (
	"context"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/security"
)

// newOAuthRebindHarness wires the OIDC identity provider onto an isolated
// database and returns the login/callback helpers shared by the rebind tests.
func newOAuthRebindHarness(t *testing.T) (*aiHarness, *waveDIdP, func(string) *httptest.ResponseRecorder) {
	t.Helper()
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
		return authURL, authURL.Query().Get("state"), cookie
	}
	callback := func(state string, cookie *http.Cookie, rebindCode string) *httptest.ResponseRecorder {
		// A rebind confirmation travels in the POST body, never the query string.
		var request *http.Request
		if rebindCode != "" {
			form := url.Values{"code": {"idp-code"}, "state": {state}, "rebind_code": {rebindCode}}
			request = httptest.NewRequest("POST", "/api/v1/auth/oauth/oidc/callback", strings.NewReader(form.Encode()))
			request.Header.Set("Content-Type", "application/x-www-form-urlencoded")
		} else {
			path := "/api/v1/auth/oauth/oidc/callback?code=idp-code&state=" + url.QueryEscape(state)
			request = httptest.NewRequest("GET", path, nil)
		}
		request.AddCookie(cookie)
		recorder := httptest.NewRecorder()
		h.Handler.ServeHTTP(recorder, request)
		return recorder
	}
	// complete runs one full OIDC login for the configured idp identity and
	// optionally carries a rebind confirmation code.
	complete := func(rebindCode string) *httptest.ResponseRecorder {
		t.Helper()
		authURL, state, cookie := startLogin()
		idp.nonce = authURL.Query().Get("nonce")
		idp.challenge = authURL.Query().Get("code_challenge")
		return callback(state, cookie, rebindCode)
	}
	return h, idp, complete
}

// seedRebindAccount inserts one existing local account bound to a legacy
// provider:randomhex external_id and returns its id, email and JWT.
func seedRebindAccount(t *testing.T, h *aiHarness, role string) (id, email, token string) {
	t.Helper()
	suffix := harnessSuffix(t)
	email = "rebind-" + suffix + "@example.test"
	if err := h.Pool.QueryRow(context.Background(),
		`INSERT INTO users (id, username, email, is_active, role, external_id, user_kind)
		 VALUES (gen_random_uuid(), $1, $2, true, $3, $4, 'human') RETURNING id::text`,
		"rebind-"+suffix, email, role, "oidc:legacyrandomhex"+suffix).Scan(&id); err != nil {
		t.Fatalf("seed rebind account: %v", err)
	}
	issued, err := security.IssueToken(h.Server.cfg.JWTSecret, id, 0, 60)
	if err != nil {
		t.Fatalf("issue token: %v", err)
	}
	return id, email, issued
}

func TestOAuthRebindPreviewAndConfirmPG(t *testing.T) {
	h, idp, complete := newOAuthRebindHarness(t)
	ctx := context.Background()
	accountID, accountEmail, accountToken := seedRebindAccount(t, h, "admin")
	subject := idp.issuer + "|idp-subject-1"

	// 1. Dry-run preview lists the affected account and changes nothing.
	w := waveDDo(h, "POST", "/api/v1/auth/oauth/rebind/preview", map[string]any{"provider": "oidc", "subject": subject}, waveDBearer(accountToken))
	if w.Code != http.StatusOK {
		t.Fatalf("preview: %d %s", w.Code, w.Body.String())
	}
	preview := waveDJSON(t, w)
	if preview["eligible"] != true || preview["already_bound"] != false {
		t.Fatalf("preview eligibility: %v", preview)
	}
	if preview["user_id"] != accountID || preview["email"] != accountEmail || preview["new_external_id"] != "oidc:"+subject {
		t.Fatalf("preview target: %v", preview)
	}
	if preview["current_external_id"] == "" || preview["confirmation_ttl_seconds"].(float64) <= 0 {
		t.Fatalf("preview fields: %v", preview)
	}
	if reasons, _ := preview["reasons"].([]any); len(reasons) != 0 {
		t.Fatalf("preview reasons: %v", preview)
	}
	// Preview is read-only: no confirmation row and no audit row.
	if n := h.count(t, "oauth_login_states", "provider=$1", "oauth-rebind:oidc"); n != 0 {
		t.Fatalf("preview wrote confirmation rows: %d", n)
	}
	if n := h.count(t, "audit_logs", "action='oauth.rebind_requested'"); n != 0 {
		t.Fatalf("preview wrote audit rows: %d", n)
	}

	// 2. Confirmation code is returned once, stored only as a hash, and audited.
	w = waveDDo(h, "POST", "/api/v1/auth/oauth/rebind/confirmations", map[string]any{"provider": "oidc", "subject": subject}, waveDBearer(accountToken))
	if w.Code != http.StatusCreated {
		t.Fatalf("confirmation: %d %s", w.Code, w.Body.String())
	}
	confirmation := waveDJSON(t, w)
	code, _ := confirmation["confirmation_code"].(string)
	if code == "" || confirmation["single_use"] != true {
		t.Fatalf("confirmation body: %v", confirmation)
	}
	var storedHash, storedNonce, storedSubject, storedEmail string
	if err := h.Pool.QueryRow(ctx, `SELECT state_hash, nonce, code_verifier, redirect_uri FROM oauth_login_states WHERE provider='oauth-rebind:oidc'`).
		Scan(&storedHash, &storedNonce, &storedSubject, &storedEmail); err != nil {
		t.Fatal(err)
	}
	if storedHash == code || storedHash != sha256Hex(code) {
		t.Fatal("confirmation code must be stored only as its SHA-256 hash")
	}
	if storedNonce != accountID || storedSubject != subject || storedEmail != accountEmail {
		t.Fatalf("stored confirmation binding: nonce=%q subject=%q email=%q", storedNonce, storedSubject, storedEmail)
	}
	if n := h.count(t, "audit_logs", "action='oauth.rebind_requested' AND user_id=$1::uuid", accountID); n != 1 {
		t.Fatalf("rebind_requested audit rows: %d", n)
	}

	// 3. A pending browser handoff for the old binding must be revoked too.
	handoff := "handoff-" + harnessSuffix(t)
	if err := h.Server.store.CreateOIDCHandoff(ctx, sha256Hex(handoff), accountID, time.Minute); err != nil {
		t.Fatal(err)
	}

	// 4. Completing with the verified new identity rebinds, revokes old
	// sessions and writes the audit row.
	idp.email = accountEmail
	w = complete(code)
	if w.Code != http.StatusOK {
		t.Fatalf("rebind callback: %d %s", w.Code, w.Body.String())
	}
	body := waveDJSON(t, w)
	userBody := body["user"].(map[string]any)
	if userBody["id"] != accountID || userBody["external_id"] != "oidc:"+subject {
		t.Fatalf("rebound user: %v", userBody)
	}
	newToken, _ := body["access_token"].(string)
	if newToken == "" {
		t.Fatal("rebind callback returned no access token")
	}
	var epoch int
	var external string
	if err := h.Pool.QueryRow(ctx, `SELECT auth_epoch, external_id FROM users WHERE id=$1::uuid`, accountID).Scan(&epoch, &external); err != nil {
		t.Fatal(err)
	}
	if epoch != 1 || external != "oidc:"+subject {
		t.Fatalf("user after rebind: epoch=%d external=%q", epoch, external)
	}
	// Old session token is revoked by the auth_epoch bump.
	if w := waveDDo(h, "GET", "/api/v1/auth/me", nil, waveDBearer(accountToken)); w.Code != http.StatusUnauthorized {
		t.Fatalf("old session token after rebind: %d %s", w.Code, w.Body.String())
	}
	if w := waveDDo(h, "GET", "/api/v1/auth/me", nil, waveDBearer(newToken)); w.Code != http.StatusOK {
		t.Fatalf("new session token after rebind: %d %s", w.Code, w.Body.String())
	}
	// Pending browser handoff code issued before the rebind is gone.
	if _, err := h.Server.store.ConsumeOIDCHandoff(ctx, sha256Hex(handoff)); err == nil {
		t.Fatal("pending handoff code survived rebind")
	}
	// Audit row records old and new bindings.
	var changes string
	if err := h.Pool.QueryRow(ctx, `SELECT changes FROM audit_logs WHERE action='oauth.rebind' AND user_id=$1::uuid`, accountID).Scan(&changes); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(changes, "oidc:legacyrandomhex") || !strings.Contains(changes, "sessions_revoked") {
		t.Fatalf("oauth.rebind audit changes: %s", changes)
	}

	// 5. The confirmation is single-use: a replay is 401.
	if w := complete(code); w.Code != http.StatusUnauthorized {
		t.Fatalf("confirmation replay: %d %s", w.Code, w.Body.String())
	}
	// 6. Already bound to the same identity: a new confirmation is 409.
	if w := waveDDo(h, "POST", "/api/v1/auth/oauth/rebind/confirmations", map[string]any{"provider": "oidc", "subject": subject}, waveDBearer(newToken)); w.Code != http.StatusConflict {
		t.Fatalf("already bound confirmation: %d %s", w.Code, w.Body.String())
	}
}

func TestOAuthRebindNegativeSecurityPG(t *testing.T) {
	h, idp, complete := newOAuthRebindHarness(t)
	ctx := context.Background()
	accountID, accountEmail, accountToken := seedRebindAccount(t, h, "developer")
	subject := idp.issuer + "|idp-subject-1"
	newConfirmation := func(subj string) string {
		t.Helper()
		w := waveDDo(h, "POST", "/api/v1/auth/oauth/rebind/confirmations", map[string]any{"provider": "oidc", "subject": subj}, waveDBearer(accountToken))
		if w.Code != http.StatusCreated {
			t.Fatalf("confirmation: %d %s", w.Code, w.Body.String())
		}
		code, _ := waveDJSON(t, w)["confirmation_code"].(string)
		return code
	}
	assertUnchanged := func() {
		t.Helper()
		var external string
		var epoch int
		if err := h.Pool.QueryRow(ctx, `SELECT external_id, auth_epoch FROM users WHERE id=$1::uuid`, accountID).Scan(&external, &epoch); err != nil {
			t.Fatal(err)
		}
		if !strings.HasPrefix(external, "oidc:legacyrandomhex") || epoch != 0 {
			t.Fatalf("account was modified: external=%q epoch=%d", external, epoch)
		}
	}

	// Email alone cannot take over an existing account (no confirmation code).
	idp.email = accountEmail
	if w := complete(""); w.Code != http.StatusConflict {
		t.Fatalf("email-only takeover: %d %s", w.Code, w.Body.String())
	}
	assertUnchanged()

	// An untrusted issuer or non-OIDC provider cannot create a confirmation.
	for _, body := range []map[string]any{
		{"provider": "oidc", "subject": "http://evil.example|idp-subject-1"},
		{"provider": "github", "subject": subject},
		{"provider": "oidc", "subject": "not-a-pair"},
	} {
		if w := waveDDo(h, "POST", "/api/v1/auth/oauth/rebind/confirmations", body, waveDBearer(accountToken)); w.Code != http.StatusUnprocessableEntity {
			t.Fatalf("untrusted confirmation %v: %d %s", body, w.Code, w.Body.String())
		}
	}
	// Unauthenticated callers cannot preview or confirm.
	if w := waveDDo(h, "POST", "/api/v1/auth/oauth/rebind/confirmations", map[string]any{"provider": "oidc", "subject": subject}, nil); w.Code != http.StatusUnauthorized {
		t.Fatalf("unauthenticated confirmation: %d %s", w.Code, w.Body.String())
	}
	// A non-admin cannot preview another account.
	otherID, _, otherToken := seedRebindAccount(t, h, "developer")
	if w := waveDDo(h, "POST", "/api/v1/auth/oauth/rebind/preview", map[string]any{"user_id": otherID, "provider": "oidc", "subject": subject}, waveDBearer(accountToken)); w.Code != http.StatusForbidden {
		t.Fatalf("cross-account preview: %d %s", w.Code, w.Body.String())
	}
	_ = otherToken

	// An administrator cannot pre-approve a rebind on another account's behalf:
	// the confirmation always binds to the authenticated actor's own account.
	adminID, _, adminToken := seedRebindAccount(t, h, "admin")
	w := waveDDo(h, "POST", "/api/v1/auth/oauth/rebind/confirmations", map[string]any{"user_id": accountID, "provider": "oidc", "subject": subject}, waveDBearer(adminToken))
	if w.Code != http.StatusCreated {
		t.Fatalf("admin confirmation: %d %s", w.Code, w.Body.String())
	}
	adminCode, _ := waveDJSON(t, w)["confirmation_code"].(string)
	var boundNonce string
	if err := h.Pool.QueryRow(ctx, `SELECT nonce FROM oauth_login_states WHERE state_hash=$1`, sha256Hex(adminCode)).Scan(&boundNonce); err != nil {
		t.Fatal(err)
	}
	if boundNonce != adminID {
		t.Fatalf("admin confirmation bound to %q, want actor %q", boundNonce, adminID)
	}
	assertUnchanged()

	// Subject mismatch: the verified identity differs from the pre-approved
	// issuer|sub; the code stays unconsumed and the account is untouched.
	code := newConfirmation(subject)
	idp.email = accountEmail
	idp.mutate = func(claims map[string]any) { claims["sub"] = "idp-subject-2" }
	if w := complete(code); w.Code != http.StatusForbidden {
		t.Fatalf("subject mismatch: %d %s", w.Code, w.Body.String())
	}
	assertUnchanged()
	var consumed *time.Time
	if err := h.Pool.QueryRow(ctx, `SELECT consumed_at FROM oauth_login_states WHERE state_hash=$1`, sha256Hex(code)).Scan(&consumed); err != nil {
		t.Fatal(err)
	}
	if consumed != nil {
		t.Fatal("subject mismatch must not consume the confirmation code")
	}
	idp.mutate = nil

	// Email mismatch: the verified email differs from the existing account's.
	idp.email = "other-" + harnessSuffix(t) + "@example.test"
	if w := complete(code); w.Code != http.StatusForbidden {
		t.Fatalf("email mismatch: %d %s", w.Code, w.Body.String())
	}
	assertUnchanged()

	// Expired confirmation: refused with 401.
	idp.email = accountEmail
	if _, err := h.Pool.Exec(ctx, `UPDATE oauth_login_states SET expires_at = now() - interval '1 minute' WHERE state_hash=$1`, sha256Hex(code)); err != nil {
		t.Fatal(err)
	}
	if w := complete(code); w.Code != http.StatusUnauthorized {
		t.Fatalf("expired confirmation: %d %s", w.Code, w.Body.String())
	}
	assertUnchanged()

	// The new binding must not belong to another account.
	takenID, _, _ := seedRebindAccount(t, h, "developer")
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET external_id=$2 WHERE id=$1::uuid`, takenID, "oidc:"+subject); err != nil {
		t.Fatal(err)
	}
	if w := waveDDo(h, "POST", "/api/v1/auth/oauth/rebind/confirmations", map[string]any{"provider": "oidc", "subject": subject}, waveDBearer(accountToken)); w.Code != http.StatusConflict {
		t.Fatalf("identity taken confirmation: %d %s", w.Code, w.Body.String())
	}
	preview := waveDJSON(t, waveDDo(h, "POST", "/api/v1/auth/oauth/rebind/preview", map[string]any{"provider": "oidc", "subject": subject}, waveDBearer(accountToken)))
	if preview["eligible"] != false || preview["conflict_user_id"] != takenID {
		t.Fatalf("identity taken preview: %v", preview)
	}
	// An inactive account cannot rebind (token is rejected at auth, and the
	// store refuses the target directly).
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET is_active=false WHERE id=$1::uuid`, accountID); err != nil {
		t.Fatal(err)
	}
	if w := waveDDo(h, "POST", "/api/v1/auth/oauth/rebind/confirmations", map[string]any{"provider": "oidc", "subject": subject}, waveDBearer(accountToken)); w.Code != http.StatusUnauthorized && w.Code != http.StatusForbidden {
		t.Fatalf("inactive account confirmation: %d %s", w.Code, w.Body.String())
	}
	if _, _, err := h.Server.store.CreateOAuthRebindConfirmation(ctx, accountID, "oidc", subject, accountEmail, time.Minute); err == nil {
		t.Fatal("inactive account must not get a confirmation")
	}
	// An agent account is never a rebind target.
	agentSuffix := harnessSuffix(t)
	var agentID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users (id, username, email, is_active, role, user_kind)
		VALUES (gen_random_uuid(), $1, $2, true, 'developer', 'agent') RETURNING id::text`, "agent-"+agentSuffix, "agent-"+agentSuffix+"@example.test").Scan(&agentID); err != nil {
		t.Fatal(err)
	}
	agentToken, err := security.IssueToken(h.Server.cfg.JWTSecret, agentID, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	if w := waveDDo(h, "POST", "/api/v1/auth/oauth/rebind/confirmations", map[string]any{"provider": "oidc", "subject": subject}, waveDBearer(agentToken)); w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("agent confirmation: %d %s", w.Code, w.Body.String())
	}
}
