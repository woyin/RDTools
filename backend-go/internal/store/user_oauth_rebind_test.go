package store

import (
	"reflect"
	"testing"
)

func TestValidRebindSubject(t *testing.T) {
	cases := map[string]bool{
		"https://idp.example|sub-1": true,
		"issuer|sub":                true,
		"|sub":                      false,
		"issuer|":                   false,
		"no-pipe":                   false,
		"   ":                       false,
	}
	for subject, want := range cases {
		if got := validRebindSubject(subject); got != want {
			t.Fatalf("validRebindSubject(%q)=%v want %v", subject, got, want)
		}
	}
}

func TestOAuthRebindReasons(t *testing.T) {
	active := User{UserKind: "human", IsActive: true}
	if reasons := OAuthRebindReasons(active, "oidc", "issuer|sub"); len(reasons) != 0 {
		t.Fatalf("eligible account has reasons: %v", reasons)
	}
	for name, tc := range map[string]struct {
		user     User
		provider string
		subject  string
	}{
		"non-oidc": {active, "github", "issuer|sub"},
		"bad sub":  {active, "oidc", "no-pipe"},
		"agent":    {User{UserKind: "agent", IsActive: true}, "oidc", "issuer|sub"},
		"inactive": {User{UserKind: "human", IsActive: false}, "oidc", "issuer|sub"},
	} {
		if reasons := OAuthRebindReasons(tc.user, tc.provider, tc.subject); len(reasons) == 0 {
			t.Fatalf("%s: expected blocking reason", name)
		}
	}
}

func TestNormalizeRebindEmail(t *testing.T) {
	if got := normalizeRebindEmail("  User@Example.COM "); got != "user@example.com" {
		t.Fatalf("normalizeRebindEmail: %q", got)
	}
	if !reflect.DeepEqual(OAuthRebindReasons(User{UserKind: "human", IsActive: true}, "oidc", "issuer|sub"), []string{}) {
		t.Fatal("eligible reasons must be an empty slice")
	}
}
