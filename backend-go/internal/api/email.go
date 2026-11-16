package api

import (
	"strings"

	"golang.org/x/net/idna"
)

// localPartAtext is the RFC 5322 atext set the reference accepts in a dot-atom
// local part; every non-ASCII code point is also allowed (ATEXT_INTL).
const localPartAtext = "!#$%&'*+-/=?^_`{|}~"

// specialUseDomains mirrors email_validator.SPECIAL_USE_DOMAIN_NAMES: those
// names can never hold a globally deliverable address, so they are refused.
var specialUseDomains = []string{"arpa", "invalid", "local", "localhost", "onion", "test"}

// normalizeEmail ports the parts of Pydantic's EmailStr (email-validator 2.3)
// the account API depends on: surrounding whitespace is stripped, the local
// part is kept byte for byte, the domain is canonicalised through IDNA/UTS-46
// (which lowercases it and punycode-decodes an xn-- form), the address must
// have a period, the top-level label must end with a letter, and special-use
// names are refused. The second result is false when the address is invalid.
func normalizeEmail(raw string) (string, bool) {
	trimmed := strings.TrimSpace(raw)
	at := strings.LastIndex(trimmed, "@")
	if at <= 0 || at == len(trimmed)-1 {
		return "", false
	}
	local, domain := trimmed[:at], trimmed[at+1:]
	if !validEmailLocalPart(local) {
		return "", false
	}
	asciiDomain, err := idna.Lookup.ToASCII(domain)
	if err != nil {
		return "", false
	}
	asciiDomain = strings.ToLower(asciiDomain)
	if !strings.Contains(asciiDomain, ".") {
		return "", false
	}
	if last := asciiDomain[len(asciiDomain)-1]; last < 'a' || last > 'z' {
		return "", false
	}
	for _, suffix := range specialUseDomains {
		if asciiDomain == suffix || strings.HasSuffix(asciiDomain, "."+suffix) {
			return "", false
		}
	}
	unicodeDomain, err := idna.Lookup.ToUnicode(asciiDomain)
	if err != nil {
		return "", false
	}
	return local + "@" + unicodeDomain, true
}

// validEmailLocalPart accepts dot-separated atext atoms: no empty atom, so no
// leading, trailing or doubled dot, and no whitespace or control character.
func validEmailLocalPart(local string) bool {
	if local == "" || strings.HasPrefix(local, ".") || strings.HasSuffix(local, ".") {
		return false
	}
	if strings.Contains(local, "..") {
		return false
	}
	for _, char := range local {
		if char >= 0x80 {
			continue // ATEXT_INTL allows every non-ASCII code point.
		}
		switch {
		case char >= 'a' && char <= 'z', char >= 'A' && char <= 'Z', char >= '0' && char <= '9':
		case strings.ContainsRune(localPartAtext+".", char):
		default:
			return false
		}
	}
	return true
}
