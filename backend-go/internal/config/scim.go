package config

import (
	"crypto/subtle"
	"fmt"
	"strings"
)

// SCIMSettings holds the dedicated SCIM 2.0 provisioning credentials. SCIM is
// disabled unless RDTOOLS_SCIM__ENABLED is true; when enabled the endpoint
// authenticates with a least-privilege service token instead of an
// administrator JWT. RDTOOLS_SCIM__TOKEN_PREVIOUS keeps the outgoing token
// valid during a rotation window.
type SCIMSettings struct {
	Enabled        bool
	OrganizationID string
	Token          string
	PreviousToken  string
}

// scimMinTokenLength is the shortest accepted service token. A shorter value is
// treated as a misconfiguration rather than a weak secret.
const scimMinTokenLength = 32

// loadSCIM reads the SCIM block. A disabled block ignores any token so a stale
// secret cannot keep the endpoint reachable.
func loadSCIM() (SCIMSettings, error) {
	settings := SCIMSettings{
		Enabled:        envBool("RDTOOLS_SCIM__ENABLED", false),
		OrganizationID: strings.TrimSpace(env("RDTOOLS_SCIM__ORGANIZATION_ID", "")),
		Token:          strings.TrimSpace(env("RDTOOLS_SCIM__TOKEN", "")),
		PreviousToken:  strings.TrimSpace(env("RDTOOLS_SCIM__TOKEN_PREVIOUS", "")),
	}
	if !settings.Enabled {
		return SCIMSettings{}, nil
	}
	if err := validateSCIMToken("RDTOOLS_SCIM__TOKEN", settings.Token); err != nil {
		return SCIMSettings{}, err
	}
	if settings.PreviousToken != "" {
		if err := validateSCIMToken("RDTOOLS_SCIM__TOKEN_PREVIOUS", settings.PreviousToken); err != nil {
			return SCIMSettings{}, err
		}
		if settings.PreviousToken == settings.Token {
			return SCIMSettings{}, fmt.Errorf("RDTOOLS_SCIM__TOKEN_PREVIOUS must differ from RDTOOLS_SCIM__TOKEN")
		}
	}
	if settings.OrganizationID != "" && !isUUID(settings.OrganizationID) {
		return SCIMSettings{}, fmt.Errorf("RDTOOLS_SCIM__ORGANIZATION_ID must be a UUID")
	}
	return settings, nil
}

func validateSCIMToken(name, value string) error {
	if value == "" {
		return fmt.Errorf("%s is required when RDTOOLS_SCIM__ENABLED=true", name)
	}
	if len(value) < scimMinTokenLength {
		return fmt.Errorf("%s must be at least %d characters", name, scimMinTokenLength)
	}
	return nil
}

func isUUID(value string) bool {
	if len(value) != 36 {
		return false
	}
	for index, char := range value {
		switch index {
		case 8, 13, 18, 23:
			if char != '-' {
				return false
			}
		default:
			if !strings.ContainsRune("0123456789abcdefABCDEF", char) {
				return false
			}
		}
	}
	return true
}

// Authorize reports whether candidate is an accepted SCIM service token. A
// disabled configuration never authorizes, and both tokens are compared in
// constant time so a rotation does not leak which one matched.
func (s SCIMSettings) Authorize(candidate string) bool {
	if !s.Enabled || candidate == "" {
		return false
	}
	current := subtle.ConstantTimeCompare([]byte(candidate), []byte(s.Token))
	previous := 0
	if s.PreviousToken != "" {
		previous = subtle.ConstantTimeCompare([]byte(candidate), []byte(s.PreviousToken))
	}
	return current|previous == 1
}

// Rotating reports whether an outgoing token is still accepted.
func (s SCIMSettings) Rotating() bool { return s.Enabled && s.PreviousToken != "" }
