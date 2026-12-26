package config

import "strings"

// OAuthSettings holds OAuth client credentials and provider endpoints.
type OAuthSettings struct {
	MicrosoftClientID, MicrosoftClientSecret, MicrosoftTenantID, MicrosoftRedirectURI string
	GitHubClientID, GitHubClientSecret                                                string
	OIDCClientID, OIDCClientSecret, OIDCTokenURL, OIDCProfileURL                      string
	// OIDC OIDC discovery values used by the state/PKCE/nonce login flow and the
	// id_token signature check. OIDCIssuer is compared with the id_token iss
	// claim when set, OIDCAuthorizeURL builds the auth_url, OIDCJWKSURL fetches
	// the signing keys and OIDCScopes defaults to "openid email profile".
	OIDCIssuer, OIDCAuthorizeURL, OIDCJWKSURL, OIDCRedirectURI, OIDCScopes string
	// OIDCOrganizationID is the organization a newly provisioned OIDC account is
	// placed in. Existing accounts are never migrated between organizations.
	OIDCOrganizationID string
	// OIDCCookieSecure forces the Secure attribute on the OIDC state cookie when
	// TLS terminates at a trusted reverse proxy.
	OIDCCookieSecure bool
	// OIDCAllowLocalIDP relaxes the outbound HTTP boundary for loopback OIDC
	// endpoints. It exists only for local browser E2E tests against the bundled
	// identity-provider fixture and must stay false in production.
	OIDCAllowLocalIDP bool
}

func loadOAuth() OAuthSettings {
	return OAuthSettings{
		MicrosoftClientID: env("RDTOOLS_AUTH__MICROSOFT__CLIENT_ID", "your-microsoft-client-id"), MicrosoftClientSecret: env("RDTOOLS_AUTH__MICROSOFT__CLIENT_SECRET", "your-microsoft-client-secret"), MicrosoftTenantID: env("RDTOOLS_AUTH__MICROSOFT__TENANT_ID", "your-microsoft-tenant-id"), MicrosoftRedirectURI: env("RDTOOLS_AUTH__MICROSOFT__REDIRECT_URI", "http://localhost:8000/api/v1/auth/microsoft/callback"),
		GitHubClientID: env("RDTOOLS_AUTH__GITHUB_CLIENT_ID", ""), GitHubClientSecret: env("RDTOOLS_AUTH__GITHUB_CLIENT_SECRET", ""), OIDCClientID: env("RDTOOLS_AUTH__OIDC_CLIENT_ID", ""), OIDCClientSecret: env("RDTOOLS_AUTH__OIDC_CLIENT_SECRET", ""), OIDCTokenURL: env("RDTOOLS_AUTH__OIDC_TOKEN_URL", ""), OIDCProfileURL: env("RDTOOLS_AUTH__OIDC_PROFILE_URL", ""),
		OIDCIssuer: env("RDTOOLS_AUTH__OIDC_ISSUER", ""), OIDCAuthorizeURL: env("RDTOOLS_AUTH__OIDC_AUTHORIZE_URL", ""), OIDCJWKSURL: env("RDTOOLS_AUTH__OIDC_JWKS_URL", ""), OIDCRedirectURI: env("RDTOOLS_AUTH__OIDC_REDIRECT_URI", "http://localhost:8000/api/v1/auth/oauth/oidc/callback"), OIDCScopes: env("RDTOOLS_AUTH__OIDC_SCOPES", "openid email profile"),
		OIDCOrganizationID: strings.TrimSpace(env("RDTOOLS_AUTH__OIDC_ORGANIZATION_ID", "")), OIDCCookieSecure: envBool("RDTOOLS_AUTH__OIDC_COOKIE_SECURE", false), OIDCAllowLocalIDP: envBool("RDTOOLS_AUTH__OIDC_ALLOW_LOCAL_IDP", false)}
}
