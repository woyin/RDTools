package security

import (
	"github.com/golang-jwt/jwt/v5"
	"testing"
	"time"
)

func TestAccessTokenRejectsMissingVersion(t *testing.T) {
	token, err := jwt.NewWithClaims(jwt.SigningMethodHS256, jwt.MapClaims{"sub": "11111111-1111-4111-8111-111111111111", "type": "mfa_pending", "exp": time.Now().Add(time.Minute).Unix()}).SignedString([]byte("test-secret"))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := ParseToken("test-secret", token); err == nil {
		t.Fatal("pending or versionless token must not authenticate as an access token")
	}
}
