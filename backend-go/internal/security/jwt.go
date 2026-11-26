package security

import (
	"errors"
	"math"
	"strconv"
	"time"

	"github.com/golang-jwt/jwt/v5"
)

var ErrInvalidToken = errors.New("invalid token")

// Claims holds the subject and token version parsed from an access token.
type Claims struct {
	Sub string
	Ver int
}

// IssueToken mirrors create_access_token: HS256 with sub, ver and exp.
func IssueToken(secret, subject string, authEpoch, expireMinutes int) (string, error) {
	claims := jwt.MapClaims{
		"sub": subject,
		"ver": authEpoch,
		"exp": time.Now().Add(time.Duration(expireMinutes) * time.Minute).Unix(),
	}
	return jwt.NewWithClaims(jwt.SigningMethodHS256, claims).SignedString([]byte(secret))
}

// ParseToken verifies the signature and returns the identity claims.
func ParseToken(secret, token string) (Claims, error) {
	parsed, err := jwt.Parse(token, func(t *jwt.Token) (any, error) {
		if t.Method.Alg() != jwt.SigningMethodHS256.Alg() {
			return nil, ErrInvalidToken
		}
		return []byte(secret), nil
	})
	if err != nil || !parsed.Valid {
		return Claims{}, ErrInvalidToken
	}
	raw, ok := parsed.Claims.(jwt.MapClaims)
	if !ok {
		return Claims{}, ErrInvalidToken
	}
	subject, _ := raw["sub"].(string)
	if subject == "" {
		return Claims{}, ErrInvalidToken
	}
	epoch := 0
	switch value := raw["ver"].(type) {
	case float64:
		if math.Trunc(value) != value || value < 0 || value >= float64(int(^uint(0)>>1)) {
			return Claims{}, ErrInvalidToken
		}
		epoch = int(value)
	case string:
		var err error
		epoch, err = strconv.Atoi(value)
		if err != nil || epoch < 0 {
			return Claims{}, ErrInvalidToken
		}
	default:
		return Claims{}, ErrInvalidToken
	}
	return Claims{Sub: subject, Ver: epoch}, nil
}
