package security

import (
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha1"
	"crypto/subtle"
	"encoding/base32"
	"encoding/binary"
	"fmt"
	"github.com/golang-jwt/jwt/v5"
	"net/url"
	"strings"
	"time"
)

// GenerateMFASecret creates a random Base32 secret for TOTP enrollment.
func GenerateMFASecret() (string, error) {
	raw := make([]byte, 20)
	if _, err := rand.Read(raw); err != nil {
		return "", err
	}
	return base32.StdEncoding.WithPadding(base32.NoPadding).EncodeToString(raw), nil
}

// TOTPURI builds an enrollment URI for the supplied RDTools account and secret.
func TOTPURI(secret, username string) string {
	q := url.Values{"secret": {secret}, "issuer": {"RDTools"}}
	return "otpauth://totp/" + url.PathEscape("RDTools:"+username) + "?" + q.Encode()
}

// TOTPCode computes the six-digit code for the supplied secret and time.
func TOTPCode(secret string, at time.Time) (string, error) {
	key, err := base32.StdEncoding.WithPadding(base32.NoPadding).DecodeString(strings.TrimRight(secret, "="))
	if err != nil {
		return "", err
	}
	var counter [8]byte
	binary.BigEndian.PutUint64(counter[:], uint64(at.Unix()/30))
	mac := hmac.New(sha1.New, key)
	mac.Write(counter[:])
	digest := mac.Sum(nil)
	offset := digest[len(digest)-1] & 15
	value := binary.BigEndian.Uint32(digest[offset:offset+4]) & 0x7fffffff
	return fmt.Sprintf("%06d", value%1000000), nil
}

// VerifyTOTP checks a six-digit code within the accepted time window.
func VerifyTOTP(secret, code string, at time.Time) bool {
	if len(code) != 6 {
		return false
	}
	for _, c := range code {
		if c < '0' || c > '9' {
			return false
		}
	}
	for _, offset := range []int{-1, 0, 1} {
		expected, err := TOTPCode(secret, at.Add(time.Duration(offset)*30*time.Second))
		if err != nil {
			return false
		}
		if subtle.ConstantTimeCompare([]byte(code), []byte(expected)) == 1 {
			return true
		}
	}
	return false
}

// IssuePendingToken signs a five-minute token for a subject awaiting MFA verification.
func IssuePendingToken(secret, subject string) (string, error) {
	return jwt.NewWithClaims(jwt.SigningMethodHS256, jwt.MapClaims{"sub": subject, "type": "mfa_pending", "exp": time.Now().Add(5 * time.Minute).Unix()}).SignedString([]byte(secret))
}

// ParsePendingToken validates the token signature, expiry, and MFA purpose before returning its subject.
func ParsePendingToken(secret, token string) (string, error) {
	parsed, err := jwt.Parse(token, func(t *jwt.Token) (any, error) {
		if t.Method.Alg() != jwt.SigningMethodHS256.Alg() {
			return nil, ErrInvalidToken
		}
		return []byte(secret), nil
	}, jwt.WithExpirationRequired())
	if err != nil || !parsed.Valid {
		return "", ErrInvalidToken
	}
	claims, ok := parsed.Claims.(jwt.MapClaims)
	if !ok || claims["type"] != "mfa_pending" {
		return "", ErrInvalidToken
	}
	subject, ok := claims["sub"].(string)
	if !ok || subject == "" {
		return "", ErrInvalidToken
	}
	return subject, nil
}
