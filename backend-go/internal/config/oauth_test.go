package config

import "testing"

// TestLoadOAuthOIDCBlock proves the OIDC settings the state/PKCE/nonce login
// flow reads: defaults keep the redirect URI and scopes, every discovery value
// comes from its RDTOOLS_AUTH__OIDC_* variable (double underscore only after
// AUTH; single underscore after OIDC).
func TestLoadOAuthOIDCBlock(t *testing.T) {
	for _, name := range []string{
		"RDTOOLS_AUTH__OIDC_ISSUER", "RDTOOLS_AUTH__OIDC_AUTHORIZE_URL", "RDTOOLS_AUTH__OIDC_JWKS_URL",
		"RDTOOLS_AUTH__OIDC_REDIRECT_URI", "RDTOOLS_AUTH__OIDC_SCOPES",
		"RDTOOLS_AUTH__OIDC_CLIENT_ID",
		"RDTOOLS_AUTH__OIDC_ORGANIZATION_ID", "RDTOOLS_AUTH__OIDC_COOKIE_SECURE",
	} {
		t.Setenv(name, "")
	}
	defaults := loadOAuth()
	if defaults.OIDCRedirectURI != "http://localhost:8000/api/v1/auth/oauth/oidc/callback" {
		t.Fatalf("default redirect: %q", defaults.OIDCRedirectURI)
	}
	if defaults.OIDCScopes != "openid email profile" {
		t.Fatalf("default scopes: %q", defaults.OIDCScopes)
	}
	if defaults.OIDCIssuer != "" || defaults.OIDCAuthorizeURL != "" || defaults.OIDCJWKSURL != "" {
		t.Fatalf("defaults must stay empty: %+v", defaults)
	}
	if defaults.OIDCOrganizationID != "" || defaults.OIDCCookieSecure {
		t.Fatalf("OIDC organization and cookie switch must default off: %+v", defaults)
	}

	t.Setenv("RDTOOLS_AUTH__OIDC_ISSUER", "https://idp.example")
	t.Setenv("RDTOOLS_AUTH__OIDC_AUTHORIZE_URL", "https://idp.example/authorize")
	t.Setenv("RDTOOLS_AUTH__OIDC_JWKS_URL", "https://idp.example/jwks")
	t.Setenv("RDTOOLS_AUTH__OIDC_REDIRECT_URI", "https://app.example/api/v1/auth/oauth/oidc/callback")
	t.Setenv("RDTOOLS_AUTH__OIDC_SCOPES", "openid email")
	t.Setenv("RDTOOLS_AUTH__OIDC_CLIENT_ID", "client-id")
	loaded := loadOAuth()
	if loaded.OIDCIssuer != "https://idp.example" || loaded.OIDCAuthorizeURL != "https://idp.example/authorize" ||
		loaded.OIDCJWKSURL != "https://idp.example/jwks" ||
		loaded.OIDCRedirectURI != "https://app.example/api/v1/auth/oauth/oidc/callback" ||
		loaded.OIDCScopes != "openid email" || loaded.OIDCClientID != "client-id" {
		t.Fatalf("loaded OIDC block: %+v", loaded)
	}
	t.Setenv("RDTOOLS_AUTH__OIDC_ORGANIZATION_ID", " 11111111-1111-4111-8111-111111111111 ")
	t.Setenv("RDTOOLS_AUTH__OIDC_COOKIE_SECURE", "true")
	secured := loadOAuth()
	if secured.OIDCOrganizationID != "11111111-1111-4111-8111-111111111111" || !secured.OIDCCookieSecure {
		t.Fatalf("loaded OIDC organization/cookie: %+v", secured)
	}
}
