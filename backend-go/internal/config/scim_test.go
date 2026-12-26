package config

import "testing"

const scimTestToken = "scim-0123456789abcdef0123456789abcdef"

func TestSCIMDefaultsToDisabled(t *testing.T) {
	setBaseEnv(t)
	t.Setenv("RDTOOLS_SCIM__ENABLED", "")
	t.Setenv("RDTOOLS_SCIM__TOKEN", scimTestToken)
	t.Setenv("RDTOOLS_SCIM__TOKEN_PREVIOUS", "")
	t.Setenv("RDTOOLS_SCIM__ORGANIZATION_ID", "")

	cfg, err := Load()
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.SCIM.Enabled || cfg.SCIM.Token != "" || cfg.SCIM.Authorize(scimTestToken) {
		t.Fatalf("SCIM must stay off and forget the token: %+v", cfg.SCIM)
	}
}

func TestSCIMRequiresATokenWhenEnabled(t *testing.T) {
	setBaseEnv(t)
	t.Setenv("RDTOOLS_SCIM__ENABLED", "true")
	t.Setenv("RDTOOLS_SCIM__TOKEN", "")
	t.Setenv("RDTOOLS_SCIM__TOKEN_PREVIOUS", "")
	t.Setenv("RDTOOLS_SCIM__ORGANIZATION_ID", "")
	if _, err := Load(); err == nil {
		t.Fatal("an enabled SCIM block without a token must fail")
	}
}

func TestSCIMRejectsShortTokens(t *testing.T) {
	setBaseEnv(t)
	t.Setenv("RDTOOLS_SCIM__ENABLED", "true")
	t.Setenv("RDTOOLS_SCIM__TOKEN", "too-short")
	t.Setenv("RDTOOLS_SCIM__TOKEN_PREVIOUS", "")
	t.Setenv("RDTOOLS_SCIM__ORGANIZATION_ID", "")
	if _, err := Load(); err == nil {
		t.Fatal("a token under 32 characters must fail")
	}
}

func TestSCIMAuthorizesCurrentAndRotatingTokens(t *testing.T) {
	setBaseEnv(t)
	previous := "scim-fedcba9876543210fedcba9876543210"
	t.Setenv("RDTOOLS_SCIM__ENABLED", "1")
	t.Setenv("RDTOOLS_SCIM__TOKEN", scimTestToken)
	t.Setenv("RDTOOLS_SCIM__TOKEN_PREVIOUS", previous)
	t.Setenv("RDTOOLS_SCIM__ORGANIZATION_ID", "12121212-1212-4121-8121-121212121211")

	cfg, err := Load()
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if !cfg.SCIM.Enabled || !cfg.SCIM.Rotating() {
		t.Fatalf("rotation window must be reported: %+v", cfg.SCIM)
	}
	if !cfg.SCIM.Authorize(scimTestToken) {
		t.Fatal("the current token must authorize")
	}
	if !cfg.SCIM.Authorize(previous) {
		t.Fatal("the outgoing token must authorize during rotation")
	}
	if cfg.SCIM.Authorize("scim-00000000000000000000000000000000") || cfg.SCIM.Authorize("") {
		t.Fatal("unknown and empty tokens must be rejected")
	}
}

func TestSCIMRejectsTheSameTokenTwice(t *testing.T) {
	setBaseEnv(t)
	t.Setenv("RDTOOLS_SCIM__ENABLED", "true")
	t.Setenv("RDTOOLS_SCIM__TOKEN", scimTestToken)
	t.Setenv("RDTOOLS_SCIM__TOKEN_PREVIOUS", scimTestToken)
	t.Setenv("RDTOOLS_SCIM__ORGANIZATION_ID", "")
	if _, err := Load(); err == nil {
		t.Fatal("a rotation must move to a new token")
	}
}

func TestSCIMRejectsANonUUIDOrganization(t *testing.T) {
	setBaseEnv(t)
	t.Setenv("RDTOOLS_SCIM__ENABLED", "true")
	t.Setenv("RDTOOLS_SCIM__TOKEN", scimTestToken)
	t.Setenv("RDTOOLS_SCIM__TOKEN_PREVIOUS", "")
	t.Setenv("RDTOOLS_SCIM__ORGANIZATION_ID", "acme")
	if _, err := Load(); err == nil {
		t.Fatal("an organization scope must be a UUID")
	}
}
