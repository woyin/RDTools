package config

// OAuthSettings holds OAuth client credentials and provider endpoints.
type OAuthSettings struct {
	MicrosoftClientID, MicrosoftClientSecret, MicrosoftTenantID, MicrosoftRedirectURI string
	GitHubClientID, GitHubClientSecret                                                string
	OIDCClientID, OIDCClientSecret, OIDCTokenURL, OIDCProfileURL                      string
}

func loadOAuth() OAuthSettings {
	return OAuthSettings{
		MicrosoftClientID: env("RDTOOLS_AUTH__MICROSOFT__CLIENT_ID", "your-microsoft-client-id"), MicrosoftClientSecret: env("RDTOOLS_AUTH__MICROSOFT__CLIENT_SECRET", "your-microsoft-client-secret"), MicrosoftTenantID: env("RDTOOLS_AUTH__MICROSOFT__TENANT_ID", "your-microsoft-tenant-id"), MicrosoftRedirectURI: env("RDTOOLS_AUTH__MICROSOFT__REDIRECT_URI", "http://localhost:8000/api/v1/auth/microsoft/callback"),
		GitHubClientID: env("RDTOOLS_AUTH__GITHUB_CLIENT_ID", ""), GitHubClientSecret: env("RDTOOLS_AUTH__GITHUB_CLIENT_SECRET", ""), OIDCClientID: env("RDTOOLS_AUTH__OIDC_CLIENT_ID", ""), OIDCClientSecret: env("RDTOOLS_AUTH__OIDC_CLIENT_SECRET", ""), OIDCTokenURL: env("RDTOOLS_AUTH__OIDC_TOKEN_URL", ""), OIDCProfileURL: env("RDTOOLS_AUTH__OIDC_PROFILE_URL", "")}
}
