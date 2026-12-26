package api

import (
	"context"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
	"time"
)

// browserOIDCLogin drives one browser OIDC login for the configured local IdP
// and returns the state, state cookie and the mutation of the IdP nonce/challenge.
func browserOIDCLogin(t *testing.T, h *aiHarness, idp *waveDIdP) (string, *http.Cookie) {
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
	idp.nonce = authURL.Query().Get("nonce")
	idp.challenge = authURL.Query().Get("code_challenge")
	var stateCookie *http.Cookie
	for _, candidate := range w.Result().Cookies() {
		if candidate.Name == oidcStateCookie {
			stateCookie = candidate
		}
	}
	if stateCookie == nil {
		t.Fatal("login did not set the state cookie")
	}
	return authURL.Query().Get("state"), stateCookie
}

// browserCallback performs a GET browser navigation to the OIDC callback with
// the state cookie and, when provided, the rebind confirmation cookie. It never
// puts the confirmation code in the URL.
func browserCallback(h *aiHarness, state string, stateCookie *http.Cookie, rebindCookie *http.Cookie) *httptest.ResponseRecorder {
	path := "/api/v1/auth/oauth/oidc/callback?code=idp-code&state=" + url.QueryEscape(state)
	request := httptest.NewRequest("GET", path, nil)
	request.Header.Set("Sec-Fetch-Mode", "navigate")
	request.Header.Set("Accept", "text/html")
	request.AddCookie(stateCookie)
	if rebindCookie != nil {
		request.AddCookie(rebindCookie)
	}
	recorder := httptest.NewRecorder()
	h.Handler.ServeHTTP(recorder, request)
	return recorder
}

func rebindCookieFrom(w *httptest.ResponseRecorder) *http.Cookie {
	for _, candidate := range w.Result().Cookies() {
		if candidate.Name == oidcRebindCookie {
			return candidate
		}
	}
	return nil
}

func handoffFromLocation(t *testing.T, location string) string {
	t.Helper()
	prefix := oidcLoginPage + "#" + oidcHandoffField + "="
	if !strings.HasPrefix(location, prefix) {
		t.Fatalf("unexpected redirect location %q", location)
	}
	code, err := url.QueryUnescape(strings.TrimPrefix(location, prefix))
	if err != nil || code == "" {
		t.Fatalf("handoff code missing from %q", location)
	}
	return code
}

// TestOAuthRebindBrowserHandoffPG covers the full browser path: an authenticated
// existing account confirms the new identity (HttpOnly cookie, code never in a
// URL), the new identity completes OIDC, the callback hands off a session via
// the /login fragment, the handoff is single-use and every audit row stays free
// of the one-time confirmation code.
func TestOAuthRebindBrowserHandoffPG(t *testing.T) {
	h, idp, _ := newOAuthRebindHarness(t)
	ctx := context.Background()
	accountID, accountEmail, accountToken := seedRebindAccount(t, h, "developer")
	subject := idp.issuer + "|idp-subject-1"

	w := waveDDo(h, "POST", "/api/v1/auth/oauth/rebind/confirmations", map[string]any{"provider": "oidc", "subject": subject}, waveDBearer(accountToken))
	if w.Code != http.StatusCreated {
		t.Fatalf("confirmation: %d %s", w.Code, w.Body.String())
	}
	confirmation := waveDJSON(t, w)
	code, _ := confirmation["confirmation_code"].(string)
	if code == "" {
		t.Fatal("confirmation returned no code")
	}
	if got := w.Header().Get("Cache-Control"); got != "no-store" {
		t.Fatalf("confirmation Cache-Control = %q, want no-store", got)
	}
	rebindCookie := rebindCookieFrom(w)
	if rebindCookie == nil {
		t.Fatal("confirmation did not set the rebind cookie")
	}
	if !rebindCookie.HttpOnly || rebindCookie.Value != code {
		t.Fatalf("rebind cookie must be HttpOnly and carry the code: httponly=%v", rebindCookie.HttpOnly)
	}
	if strings.Contains(w.Body.String(), "rebind_code=") {
		t.Fatal("confirmation response must not embed the code in a URL")
	}

	// New identity completes a browser OIDC login while the confirmation cookie
	// is present. The callback redirects to the fixed /login fragment.
	idp.email = accountEmail
	state, stateCookie := browserOIDCLogin(t, h, idp)
	w = browserCallback(h, state, stateCookie, rebindCookie)
	if w.Code != http.StatusSeeOther {
		t.Fatalf("browser rebind callback: %d %s", w.Code, w.Body.String())
	}
	location := w.Header().Get("Location")
	if strings.Contains(location, code) || strings.Contains(location, oauthRebindCodeField) {
		t.Fatalf("redirect location leaked the confirmation code: %q", location)
	}
	if cleared := rebindCookieFrom(w); cleared == nil || cleared.MaxAge >= 0 {
		t.Fatalf("rebind cookie was not cleared after callback: %+v", cleared)
	}
	handoffCode := handoffFromLocation(t, location)

	// The fragment handoff code exchanges for a working session of the rebound
	// account; a replay of the handoff code is rejected.
	w = waveDDo(h, "POST", "/api/v1/auth/oidc/handoff", map[string]any{"code": handoffCode}, nil)
	if w.Code != http.StatusOK {
		t.Fatalf("handoff exchange: %d %s", w.Code, w.Body.String())
	}
	newToken, _ := waveDJSON(t, w)["access_token"].(string)
	if newToken == "" {
		t.Fatal("handoff exchange returned no access token")
	}
	if w := waveDDo(h, "GET", "/api/v1/auth/me", nil, waveDBearer(newToken)); w.Code != http.StatusOK {
		t.Fatalf("new session token: %d %s", w.Code, w.Body.String())
	}
	if w := waveDDo(h, "POST", "/api/v1/auth/oidc/handoff", map[string]any{"code": handoffCode}, nil); w.Code != http.StatusUnauthorized {
		t.Fatalf("handoff replay: %d %s", w.Code, w.Body.String())
	}
	// The old session token was revoked by the auth_epoch bump.
	if w := waveDDo(h, "GET", "/api/v1/auth/me", nil, waveDBearer(accountToken)); w.Code != http.StatusUnauthorized {
		t.Fatalf("old session token: %d %s", w.Code, w.Body.String())
	}

	var epoch int
	var external string
	if err := h.Pool.QueryRow(ctx, "SELECT auth_epoch, external_id FROM users WHERE id=$1::uuid", accountID).Scan(&epoch, &external); err != nil {
		t.Fatal(err)
	}
	if epoch != 1 || external != "oidc:"+subject {
		t.Fatalf("user after browser rebind: epoch=%d external=%q", epoch, external)
	}

	// The one-time confirmation code must never be persisted in audit rows.
	var auditHits int
	if err := h.Pool.QueryRow(ctx, "SELECT count(*) FROM audit_logs WHERE changes LIKE $1 OR COALESCE(user_agent,'') LIKE $1", "%"+code+"%").Scan(&auditHits); err != nil {
		t.Fatal(err)
	}
	if auditHits != 0 {
		t.Fatalf("confirmation code leaked into %d audit rows", auditHits)
	}

	// Replaying the consumed cookie on a fresh OIDC login is refused and leaves
	// the account untouched.
	idp.mutate = func(claims map[string]any) { claims["sub"] = "browser-subject-2" }
	state, stateCookie = browserOIDCLogin(t, h, idp)
	w = browserCallback(h, state, stateCookie, rebindCookie)
	if w.Code != http.StatusUnauthorized {
		t.Fatalf("consumed cookie replay: %d %s", w.Code, w.Body.String())
	}
	idp.mutate = nil
	if err := h.Pool.QueryRow(ctx, "SELECT auth_epoch, external_id FROM users WHERE id=$1::uuid", accountID).Scan(&epoch, &external); err != nil {
		t.Fatal(err)
	}
	if epoch != 1 || external != "oidc:"+subject {
		t.Fatalf("replay changed the account: epoch=%d external=%q", epoch, external)
	}
}

// TestOAuthRebindQueryCodeRejectedPG proves the confirmation code is never read
// from the callback query string, so it cannot leak through URLs or access logs.
func TestOAuthRebindQueryCodeRejectedPG(t *testing.T) {
	h, idp, _ := newOAuthRebindHarness(t)
	ctx := context.Background()
	accountID, accountEmail, accountToken := seedRebindAccount(t, h, "developer")
	subject := idp.issuer + "|query-subject-1"

	w := waveDDo(h, "POST", "/api/v1/auth/oauth/rebind/confirmations", map[string]any{"provider": "oidc", "subject": subject}, waveDBearer(accountToken))
	if w.Code != http.StatusCreated {
		t.Fatalf("confirmation: %d %s", w.Code, w.Body.String())
	}
	code, _ := waveDJSON(t, w)["confirmation_code"].(string)

	// Present the code in the query string only (no rebind cookie). It must be
	// ignored: the callback behaves as a normal login and the existing account
	// email conflicts (409), leaving the confirmation unconsumed.
	idp.email = accountEmail
	state, stateCookie := browserOIDCLogin(t, h, idp)
	path := "/api/v1/auth/oauth/oidc/callback?code=idp-code&state=" + url.QueryEscape(state) + "&" + oauthRebindCodeField + "=" + url.QueryEscape(code)
	request := httptest.NewRequest("GET", path, nil)
	request.AddCookie(stateCookie)
	recorder := httptest.NewRecorder()
	h.Handler.ServeHTTP(recorder, request)
	if recorder.Code != http.StatusConflict {
		t.Fatalf("query-string rebind code was honoured: %d %s", recorder.Code, recorder.Body.String())
	}
	var consumed *time.Time
	if err := h.Pool.QueryRow(ctx, "SELECT consumed_at FROM oauth_login_states WHERE state_hash=$1", sha256Hex(code)).Scan(&consumed); err != nil {
		t.Fatal(err)
	}
	if consumed != nil {
		t.Fatal("query-string callback must not consume the confirmation code")
	}
	var external string
	if err := h.Pool.QueryRow(ctx, "SELECT external_id FROM users WHERE id=$1::uuid", accountID).Scan(&external); err != nil {
		t.Fatal(err)
	}
	if !strings.HasPrefix(external, "oidc:legacyrandomhex") {
		t.Fatalf("query-string callback rebound the account: external=%q", external)
	}
}

// TestOAuthRebindFailureReplayPG replays a failed attempt (subject mismatch),
// proves the code is not burnt and the cookie is cleared, then completes once
// and rejects the second replay.
func TestOAuthRebindFailureReplayPG(t *testing.T) {
	h, idp, _ := newOAuthRebindHarness(t)
	ctx := context.Background()
	accountID, accountEmail, accountToken := seedRebindAccount(t, h, "developer")
	subject := idp.issuer + "|idp-subject-1"

	w := waveDDo(h, "POST", "/api/v1/auth/oauth/rebind/confirmations", map[string]any{"provider": "oidc", "subject": subject}, waveDBearer(accountToken))
	if w.Code != http.StatusCreated {
		t.Fatalf("confirmation: %d %s", w.Code, w.Body.String())
	}
	code, _ := waveDJSON(t, w)["confirmation_code"].(string)
	rebindCookie := rebindCookieFrom(w)
	if rebindCookie == nil {
		t.Fatal("confirmation did not set the rebind cookie")
	}

	// Failed attempt: the verified subject does not match the pre-approved one.
	idp.email = accountEmail
	idp.mutate = func(claims map[string]any) { claims["sub"] = "replay-subject-other" }
	state, stateCookie := browserOIDCLogin(t, h, idp)
	w = browserCallback(h, state, stateCookie, rebindCookie)
	if w.Code != http.StatusForbidden {
		t.Fatalf("subject mismatch: %d %s", w.Code, w.Body.String())
	}
	if cleared := rebindCookieFrom(w); cleared == nil || cleared.MaxAge >= 0 {
		t.Fatalf("failed callback must clear the rebind cookie: %+v", cleared)
	}
	var consumed *time.Time
	if err := h.Pool.QueryRow(ctx, "SELECT consumed_at FROM oauth_login_states WHERE state_hash=$1", sha256Hex(code)).Scan(&consumed); err != nil {
		t.Fatal(err)
	}
	if consumed != nil {
		t.Fatal("failed attempt must not consume the confirmation code")
	}

	// Retry with the correct identity via the POST body (programmatic retry):
	// the same code still completes exactly once.
	idp.mutate = nil
	state, stateCookie = browserOIDCLogin(t, h, idp)
	form := url.Values{"code": {"idp-code"}, "state": {state}, oauthRebindCodeField: {code}}
	request := httptest.NewRequest("POST", "/api/v1/auth/oauth/oidc/callback", strings.NewReader(form.Encode()))
	request.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	request.AddCookie(stateCookie)
	recorder := httptest.NewRecorder()
	h.Handler.ServeHTTP(recorder, request)
	if recorder.Code != http.StatusOK {
		t.Fatalf("retry after failure: %d %s", recorder.Code, recorder.Body.String())
	}
	if strings.Contains(recorder.Header().Get("Location"), code) {
		t.Fatal("retry response leaked the confirmation code in a URL")
	}

	// Second replay of the same code is rejected and leaves the binding intact.
	state, stateCookie = browserOIDCLogin(t, h, idp)
	w = browserCallback(h, state, stateCookie, rebindCookie)
	if w.Code != http.StatusUnauthorized {
		t.Fatalf("replay after success: %d %s", w.Code, w.Body.String())
	}
	var epoch int
	var external string
	if err := h.Pool.QueryRow(ctx, "SELECT auth_epoch, external_id FROM users WHERE id=$1::uuid", accountID).Scan(&epoch, &external); err != nil {
		t.Fatal(err)
	}
	if epoch != 1 || external != "oidc:"+subject {
		t.Fatalf("account after replay: epoch=%d external=%q", epoch, external)
	}
}
