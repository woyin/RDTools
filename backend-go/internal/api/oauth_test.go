package api

import (
	"context"
	"net/http/httptest"
	"strings"
	"testing"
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
	w := httptest.NewRecorder()
	handler.ServeHTTP(w, httptest.NewRequest("POST", "/api/v1/auth/oauth/oidc/callback?code=abc", nil))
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
		_, err := h.Pool.Exec(context.Background(), `DELETE FROM users WHERE email=$1`, email)
		if err != nil {
			t.Error(err)
		}
	})
	existing, err := h.Server.store.UserByID(ctx, h.UserID)
	if err != nil {
		t.Fatal(err)
	}
	created, err := h.Server.store.OAuthUser(ctx, email, existing.Username, "oidc")
	if err != nil {
		t.Fatal(err)
	}
	if created.Username != existing.Username+"_1" || created.Role != "developer" || created.HashedPassword != nil || created.ExternalID == nil {
		t.Fatalf("new OAuth identity: %+v", created)
	}
	matched, err := h.Server.store.OAuthUser(ctx, email, "ignored", "github")
	if err != nil || matched.ID != created.ID {
		t.Fatalf("match existing: %+v %v", matched, err)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET user_kind='agent' WHERE id=$1::uuid`, created.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Server.store.OAuthUser(ctx, email, "ignored", "oidc"); err == nil {
		t.Fatal("agent OAuth must be rejected")
	}
}
